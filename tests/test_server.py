import asyncio
import socket
import threading

import pytest

from xairsim import osc
from xairsim.catalog import Catalog
from xairsim.codec import Codec
from xairsim.server import serve
from xairsim.state import State

CATALOG = Catalog.load()


@pytest.fixture()
def server():
    state, box, loop_box = State(CATALOG, "TestMixer"), {}, {}
    started = threading.Event()

    async def main():
        loop_box["loop"], loop_box["stop"] = asyncio.get_running_loop(), asyncio.Event()
        ready = asyncio.get_running_loop().create_future()
        task = asyncio.create_task(serve(state, "127.0.0.1", 0, ready))
        box["port"], box["proto"] = await ready
        started.set()
        await loop_box["stop"].wait()
        task.cancel()

    t = threading.Thread(target=lambda: asyncio.run(main()), daemon=True)
    t.start()
    assert started.wait(5)
    state.proto = box["proto"]
    yield box["port"], state
    loop_box["loop"].call_soon_threadsafe(loop_box["stop"].set)
    t.join(2)


class Client:
    def __init__(self, port):
        self.addr = ("127.0.0.1", port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(0.4)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16 * 1024 * 1024)   # initall pushes ~3.6k datagrams at once

    def send(self, path, *args):
        self.sock.sendto(osc.encode(path, *args), self.addr)

    def recv(self):
        try:
            return osc.decode(self.sock.recvfrom(65535)[0])[0]
        except socket.timeout:
            return None

    def ask(self, path, *args):
        self.send(path, *args)
        return self.recv()


def test_xinfo_and_get_set(server):
    port, state = server
    c = Client(port)
    info = c.ask("/xinfo")
    assert info.args[1:] == ["TestMixer", "XR18", "1.26"] and info.args[0] == "127.0.0.1"
    m = c.ask("/ch/01/mix/fader")
    assert m.tags == "f" and m.args[0] == pytest.approx(state.get("/ch/01/mix/fader"))
    m = c.ask("/ch/01/mix/fader", 0.5)
    assert m.args[0] == pytest.approx(512 / 1023, abs=1e-6) and state.get("/ch/01/mix/fader") == m.args[0]   # 1024-step grid
    assert c.ask("/ch/01/mix/fader", 7.0).args[0] == 1.0          # clamped
    assert c.ask("/ch/01/config/name", "Kick").args == ["Kick"]
    assert c.ask("/ch/01/config/color", 99).args == [15]          # enum clamp
    assert c.ask("/ch/01/config/name", 5) is None                 # wrong type rejected
    assert c.ask("/no/such/path") is None


def test_xremote_echo_to_others(server):
    port, _ = server
    a, b = Client(port), Client(port)
    b.send("/xremote")
    assert b.ask("/xinfo")                                         # b registered (and processed)
    assert a.ask("/lr/mix/on", 0).args == [0]                      # plain client: acked
    echo = b.recv()
    assert echo.address == "/lr/mix/on" and echo.args == [0]


def test_xremotenfb_gets_no_echo_of_own_sets(server):
    port, _ = server
    a, b = Client(port), Client(port)
    a.send("/xremotenfb")
    b.send("/xremotenfb")
    b.ask("/xinfo")
    a.send("/ch/02/mix/fader", 0.4)
    assert b.recv().address == "/ch/02/mix/fader"                  # others are told
    assert a.recv() is None                                        # the sender is not


def test_node_query(server):
    port, state = server
    c = Client(port)
    c.ask("/ch/03/config/name", "Bass")
    m = c.ask("/ch/03/config")
    assert m.address == "/ch/03/config" and m.tags == "siii" and m.args[0] == "Bass"
    m = c.ask("/ch/01/mix/01")                                     # odd send: level, grpon, tap, pan
    assert m.tags == "fiif"
    assert c.ask("/ch/01/mix/02").tags == "fii"
    assert len(c.ask("/fx/1/par").args) == 64 and len(c.ask("/bus/2/geq").args) == 31


def test_meter_subscription(server):
    port, state = server
    c = Client(port)
    c.send("/batchsubscribe", "meters/1", "/meters/1", 7, 7, 1)
    c.sock.settimeout(1.0)
    m = c.recv()
    assert m.address == "meters/1" and m.tags == "b"
    import struct
    n = struct.unpack("<i", m.args[0][:4])[0]
    assert n == 40 and len(m.args[0]) == 4 + 2 * n
    c.send("/unsubscribe", "meters/1")
    c.ask("/xinfo")                                                # drain until after the unsubscribe
    c.sock.settimeout(0.3)
    while c.recv():
        pass
    assert c.recv() is None


def test_readonly_and_snapshots(server):
    port, state = server
    c = Client(port)
    c.send("/xremotenfb")
    c.ask("/xinfo")
    assert c.ask("/-stat/tape/etime", 5) is None                  # read-only, /xremotenfb: no echo to the writer ...
    assert c.ask("/-stat/tape/etime").args == [5]                 # ... but the console keeps the written value (see test_edge_cases)
    assert state.get("/-stat/tape/etime") == 0                    # the real state is untouched
    c.send("/bus/1/mix/fader", 0.3)
    c.send("/-snap/name", "Mine")
    c.send("/-snap/save", 3)
    seq = [c.recv() for _ in range(6)]
    assert [m.address for m in seq] == ["/-snapstore/name", "/-snapstore/03/scope", "/-snap/save",
                                       "/-snap/03/name", "/-snap/index", "/-snapstore/index"]
    assert c.ask("/-snap/03") is not None and c.ask("/-snap/03").args[0] == "Mine"
    c.send("/bus/1/mix/fader", 0.9)
    c.send("/-snap/load", 3)
    got = {}
    for _ in range(6):
        m = c.recv()
        if m:
            got[m.address] = m.args[0]
    assert got["/-snap/load"] == 0 and got["/bus/1/mix/fader"] == pytest.approx(0.3, abs=1 / 1023 / 2)


def test_catalog_scale_codecs():
    f = Codec.from_scale({"kind": "fader"})
    assert f.to_eng(0.75) == pytest.approx(0.0) and f.to_eng(1.0) == pytest.approx(10.0)
    assert f.to_eng(0.0) == float("-inf") and f.to_float(0.0) == pytest.approx(0.75)
    for eng in (-60, -30, -10, 5):
        assert f.to_eng(f.to_float(eng)) == pytest.approx(eng)
    log = Codec.from_scale({"kind": "log", "min": 20, "max": 20000})
    assert log.to_eng(0.5) == pytest.approx(632.4555, rel=1e-4)
    assert log.to_float(log.to_eng(0.3)) == pytest.approx(0.3)
    q = Codec.from_scale({"kind": "log", "min": 10, "max": 0.3})
    assert q.to_eng(0.0) == pytest.approx(10) and q.to_eng(1.0) == pytest.approx(0.3)


def test_log_2026_12_04_gaps(server):
    """Paths X-Air Edit used that were unknown before (log 2026-12-04 11:05)."""
    port, _ = server
    c = Client(port)
    c.sock.sendto(b"/xinfo", c.addr)                         # unpadded discovery packet gets an answer
    assert c.recv().address == "/xinfo"
    assert c.ask("/-localprefs/winontop", 1) is None         # client-local prefs: silently ignored
    for path in ("/lr/geq/20", "/lr/geq/31.5", "/lr/geq/1k", "/bus/3/geq/20k", "/ch/01/insert/sel",
                 "/bus/1/insert/sel", "/lr/insert/sel"):
        assert c.ask(path).args is not None, path
    assert c.ask("/-prefs/rta/peakhold") is None             # write-only on the real mixer: queries get no answer
    assert len(c.ask("/lr/geq").args) == 31


def test_savestate_action_writes_state_file(server, tmp_path):
    port, state = server
    f = tmp_path / "state.json"
    c = Client(port)
    c.sock.sendto(osc.encode("/-action/savestate", 1), c.addr)      # no --state file: silently nothing
    assert c.ask("/xinfo") is not None and not f.exists()
    state.proto.state_file = str(f)
    c.sock.sendto(osc.encode("/-action/savestate", 1), c.addr)
    assert c.ask("/xinfo") is not None and f.exists()


def test_strip_names_are_capped_at_16_characters():
    from xairsim.catalog import Catalog
    from xairsim.state import State
    st = State(Catalog.load())
    st.set("/ch/01/config/name", "ABCDEFGHIJKLMNOPQRSTUV")
    st.set("/bus/2/config/name", "short")
    assert st.get("/ch/01/config/name") == "ABCDEFGHIJKLMNOP" and st.get("/bus/2/config/name") == "short"
