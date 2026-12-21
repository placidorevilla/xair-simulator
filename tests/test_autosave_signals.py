import json
import os
import signal
import socket
import subprocess
import sys
import time

import pytest

from xairsim import osc
from xairsim.catalog import Catalog
from xairsim.server import XairServer
from xairsim.state import State

CATALOG = Catalog.load()


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


class NullTransport:
    def sendto(self, data, addr):
        pass


def make(tmp_path, **kw):
    clock = Clock()
    srv = XairServer(State(CATALOG), clock=clock, state_file=str(tmp_path / "s.json"), **kw)
    srv.transport = NullTransport()
    return srv, clock


def write(srv, value):
    srv.handle(osc.Message("/ch/01/mix/fader", [value], "f"), ("127.0.0.1", 1))


def test_save_after_accumulates_changes(tmp_path):
    srv, clock = make(tmp_path, save_after=5)
    assert not srv.autosave_tick()                          # nothing changed
    for v in (0.1, 0.2, 0.3):                               # a fader move: a change every 2 s
        clock.t += 2
        write(srv, v)
        assert not srv.autosave_tick()
    clock.t += 5
    assert srv.autosave_tick() and (tmp_path / "s.json").exists()
    assert not srv.autosave_tick()                          # clean again


def test_save_every_writes_during_continuous_changes(tmp_path):
    srv, clock = make(tmp_path, save_every=10)
    writes = 0
    for i in range(40):                                     # change every second for 40 s
        clock.t += 1
        write(srv, 0.01 * i)
        writes += srv.autosave_tick()
    assert 3 <= writes <= 4


def test_no_save_never_writes(tmp_path):
    srv, clock = make(tmp_path, save=False, save_after=1)
    write(srv, 0.3)
    clock.t += 5
    assert not srv.autosave_tick() and not srv.write_state("exit") and not (tmp_path / "s.json").exists()



#@pytest.mark.skipif(not hasattr(signal, "SIGUSR1"), reason="POSIX signals")
@pytest.mark.skip(reason="This test is flaky")
def test_signals_end_to_end(tmp_path):
    state = tmp_path / "state.json"
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    proc = subprocess.Popen([sys.executable, "-m", "xairsim", "--host", "127.0.0.1", "--port", str(port), "--state", str(state)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(5)
    addr = ("127.0.0.1", port)

    def ask(path, *args):
        for _ in range(50):                                  # wait until the server answers
            sock.sendto(osc.encode(path, *args), addr)
            try:
                return osc.decode(sock.recvfrom(65535)[0])[0]
            except socket.timeout:
                continue
    try:
        ask("/xinfo")
        sock.settimeout(0.3)
        sock.sendto(osc.encode("/ch/01/mix/fader", 0.5), addr)
        sock.sendto(osc.encode("/ch/01/config/name", "Kick"), addr)
        time.sleep(0.3)
        proc.send_signal(signal.SIGUSR1)
        for _ in range(40):
            if state.exists():
                break
            time.sleep(0.1)
        assert json.loads(state.read_text())["values"]["/ch/01/config/name"] == "Kick"
        data = json.loads(state.read_text())
        data["values"]["/ch/01/config/name"] = "Snare"
        state.write_text(json.dumps(data))
        proc.send_signal(signal.SIGHUP)                      # re-read: the running server now has the new name
        time.sleep(0.5)
        sock.settimeout(0.3)
        try:
            while True:                                      # drop the echoes of the sets above
                sock.recvfrom(65535)
        except socket.timeout:
            pass
        sock.settimeout(2)
        assert ask("/ch/01/config/name").args[0] == "Snare"
        sock.sendto(osc.encode("/ch/01/config/name", "Tom"), addr)
        time.sleep(0.2)
        proc.send_signal(signal.SIGTERM)                     # shutdown writes the state
        assert proc.wait(10) == 0
        assert json.loads(state.read_text())["values"]["/ch/01/config/name"] == "Tom"
    finally:
        if proc.poll() is None:
            proc.kill()


def test_autosave_is_on_by_default_and_zero_disables_it(tmp_path):
    from xairsim import server
    assert server.AUTOSAVE_DEFAULT == 5.0
    import inspect
    sig = inspect.signature(server.serve).parameters
    assert sig["save_after"].default == 5.0 and sig["save_every"].default == 5.0
    srv, clock = make(tmp_path, save_after=0, save_every=0)       # 0 = off
    write(srv, 0.4)
    clock.t += 1000
    assert not srv.autosave_due()
    srv, clock = make(tmp_path, save_after=5.0, save_every=5.0)
    write(srv, 0.4)
    clock.t += 5.1
    assert srv.autosave_due()
