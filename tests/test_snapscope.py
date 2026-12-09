"""Snapshot scope (59 items, the /-snapstore code) and scoped recall."""
import pytest

from xairsim import snapscope
from xairsim.state import State
from test_server import CATALOG, Client, server  # noqa: F401  (fixture)


def scope_without(*names, only=None):
    flags = ["+"] * snapscope.SIZE
    for n in names:
        flags[snapscope.ITEMS.index(n)] = "-"
    return "".join(flags)


def test_items_are_59_and_unique():
    assert snapscope.SIZE == 59 and len(set(snapscope.ITEMS)) == 59
    assert snapscope.ITEMS[0] == "Ch01" and snapscope.ITEMS[20] == "Fx4" and snapscope.ITEMS[31] == "LR"


def test_code_known_vectors():
    assert snapscope.encode(snapscope.SCOPE_ALL) == "OOOOOOOOOOOOOOG"       # seen on a real console
    assert snapscope.encode("-" * 59) == "@" * 15
    one = "+" + "-" * 58                                                    # bit 0 -> character 0 = 0x40 + 1
    assert snapscope.encode(one) == "A" + "@" * 14
    assert snapscope.encode("-----+" + "-" * 53) == "@B" + "@" * 13          # bit 5 = bit 1 of character 1


@pytest.mark.parametrize("scope", ["+" * 59, "-" * 59, "+-" * 29 + "+", "--++" * 14 + "+--"])
def test_code_roundtrip(scope):
    assert snapscope.decode(snapscope.encode(scope)) == scope


def test_scoped_recall():
    s = State(CATALOG)
    s.values["/ch/01/mix/fader"], s.values["/ch/01/mix/on"], s.values["/ch/02/mix/fader"] = 0.3, 1, 0.3
    s.values["/-snap/name"] = "A"
    assert s.snap_save(5) == "OOOOOOOOOOOOOOG"
    assert s.values["/-snapstore/05/scope"] == "OOOOOOOOOOOOOOG"
    s.values["/ch/01/mix/fader"], s.values["/ch/01/mix/on"], s.values["/ch/02/mix/fader"] = 0.9, 0, 0.9
    s.values["/-snap/05/scope"] = scope_without("Fader/Pan", "Ch02")
    changed = s.snap_load(5)
    assert s.values["/ch/01/mix/fader"] == 0.9 and s.values["/ch/02/mix/fader"] == 0.9    # Fader/Pan excluded
    assert s.values["/ch/01/mix/on"] == 1 and "/ch/01/mix/on" in changed                   # Mute included
    assert not any(p.startswith(("/-snap", "/-prefs", "/-stat")) for p in changed)
    s.values["/-snap/05/scope"] = snapscope.SCOPE_ALL
    assert "/ch/02/mix/fader" in s.snap_load(5) and s.values["/ch/02/mix/fader"] == 0.3


def test_saved_scope_limits_recall():
    s = State(CATALOG)
    s.values["/-snap/07/scope"] = scope_without("Bus1")
    s.values["/bus/1/mix/fader"] = 0.2
    s.snap_save(7)
    assert s.values["/-snapstore/07/scope"] == snapscope.encode(scope_without("Bus1"))
    s.values["/bus/1/mix/fader"] = 0.8
    s.values["/-snap/07/scope"] = snapscope.SCOPE_ALL                    # load asks for everything, but Bus1 was not saved
    assert s.snap_load(7) == [] or "/bus/1/mix/fader" not in s.snap_load(7)
    assert s.values["/bus/1/mix/fader"] == 0.8


def test_server_pushes_the_saved_scope(server):
    port, _ = server
    c = Client(port)
    c.send("/xremotenfb")
    c.ask("/xinfo")
    scope = scope_without("Dyn", "EQ")
    c.send("/-snap/name", "Partial")
    c.send("/-snap/02/scope", scope)
    c.send("/-snap/save", 2)
    seq = {m.address: m.args[0] for m in (c.recv() for _ in range(6)) if m}
    assert seq["/-snapstore/02/scope"] == snapscope.encode(scope)
    assert c.ask("/-snap/02/scope").args[0] == scope
    c.send("/-snap/delete", 2)
    seq = {m.address: m.args[0] for m in (c.recv() for _ in range(4)) if m}
    assert seq["/-snapstore/02/scope"] == "OOOOOOOOOOOOOOG" and seq["/-snap/02/scope"] == "+" * 59


@pytest.mark.parametrize("path,items", [
    ("/ch/03/mix/lr", ["Ch03", "Mute"]),               # the main assignment is part of Mute
    ("/ch/03/mix/on", ["Ch03", "Mute"]),
    ("/ch/03/grp/mute", ["Ch03", "Config"]),           # mute group membership is part of Config
    ("/ch/03/grp/dca", ["Ch03", "Config"]),
    ("/bus/2/insert/on", ["Bus2", "Input"]),           # the insert belongs to Input
    ("/lr/insert/sel", ["LR", "Input"]),
    ("/ch/03/preamp/rtnsw", ["Ch03", "Input"]),
    ("/ch/03/config/insrc", ["Ch03", "Source"]),
    ("/rtn/2/grp/mute", ["Fx2", "Config"]),
    ("/rtn/aux/mix/lr", ["Aux", "Mute"]),
    ("/fxsend/1/grp/mute", ["FxSend1", "Config"]),
    ("/headamp/05/gain", ["Ch05", "Input"]),
    ("/headamp/17/gain", ["Aux", "Source"]),           # the aux input gain follows Source
])
def test_measured_item_map(path, items):
    assert sorted(snapscope.ITEMS[i] for i in snapscope.items_of(path)) == sorted(items)
