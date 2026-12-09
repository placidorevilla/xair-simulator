"""Behaviour measured on a real console (edge cases): initall push sequence, writes to read-only leaves, empty factory library."""
from test_factory import drain  # noqa: F401
from test_server import Client, server  # noqa: F401

from xairsim import server as server_module


def test_initall_pushes_only_changes_then_two_zeros(server):  # noqa: F811
    port, state = server
    c = Client(port)
    c.send("/xremote")
    c.ask("/xinfo")
    c.send("/-action/initall", 1)                       # nothing differs: only the two end markers
    assert [(m.address, m.args) for m in drain(c)] == [("/-action/initall", [0])] * 2
    c.send("/ch/01/mix/fader", 0.5)
    drain(c)
    c.send("/-action/initall", 1)
    got = [(m.address, m.args[0]) for m in drain(c)]
    assert got == [("/ch/01/mix/fader", state.get("/ch/01/mix/fader")), ("/-action/initall", 0), ("/-action/initall", 0)]


def test_write_to_read_only_leaf_is_kept_until_the_mixer_changes_it(server):  # noqa: F811
    port, state = server
    c = Client(port)
    path = "/-stat/networks/01/ssid"
    assert c.ask(path).args == [""]
    assert c.ask(path, "meh").args == ["meh"]           # the console answers with the written value
    assert c.ask(path).args == ["meh"]                  # ... and keeps returning it
    assert state.get(path) == ""                        # the stored state is not touched
    state.values[path] = "net"                          # the mixer changes it itself: the written value is gone
    assert c.ask(path).args == ["net"]
    assert c.ask(path, 5) is None                       # wrong type: ignored


def test_factory_snapshot_library_is_empty(server):  # noqa: F811
    _, state = server
    for n in range(1, 65):
        assert state.get(f"/-snap/{n:02d}/name") == ""
        assert state.get(f"/-snap/{n:02d}/scope") == "+" * 59
        assert state.get(f"/-snapstore/{n:02d}/scope") == "OOOOOOOOOOOOOOG"
    assert state.get("/-snap/name") == "" and state.get("/-snap/index") == 1


def test_meter_subscription_lasts_5_seconds():
    assert server_module.SUB_TTL == 5.0


def test_rtnsrc_factory_values(server):  # noqa: F811
    _, state = server
    assert [state.get(f"/rtn/{n}/config/rtnsrc") for n in (1, 2, 3, 4)] == [0, 1, 2, 3]
    assert state.get("/rtn/aux/config/rtnsrc") == 8
