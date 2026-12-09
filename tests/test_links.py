import pytest

from xairsim import links
from xairsim.catalog import Catalog
from xairsim.state import State

from test_server import Client, server  # noqa: F401  (fixture)


def fresh():
    return State(Catalog.load()).values


def drain(c):
    out = []
    while (m := c.recv()) is not None:
        out.append(m)
    return out


def test_apply_link_copies_odd_to_even_and_pans():
    v = fresh()
    v["/ch/07/dyn/thr"], v["/ch/07/config/name"], v["/ch/07/mix/fader"] = 0.3, "DI", 0.5
    v["/headamp/07/gain"], v["/ch/08/config/name"] = 0.2, "MIC"
    paths = dict(links.apply_link(v, links.pair_of("ch", 8)))
    assert paths["/ch/08/dyn/thr"] == 0.3 and paths["/ch/08/mix/fader"] == 0.5
    assert paths["/headamp/08/gain"] == 0.2
    assert v["/ch/08/config/name"] == "MIC"                       # name is not linked
    assert v["/ch/07/mix/pan"] == 0.0 and v["/ch/08/mix/pan"] == 1.0
    assert v["/ch/07/mix/03/pan"] == 0.0 and v["/ch/08/mix/05/pan"] == 1.0


def test_linkcfg_disables_group():
    v = fresh()
    v["/ch/07/dyn/thr"] = 0.3
    v["/config/linkcfg/dyn"] = 0
    assert "/ch/08/dyn/thr" not in dict(links.apply_link(v, links.pair_of("ch", 7)))


def test_mirror_only_when_linked():
    v = fresh()
    v["/ch/07/eq/2/g"] = 0.8
    assert links.mirror(v, "/ch/07/eq/2/g") is None              # pair not linked
    v["/config/chlink/7-8"] = 1
    assert links.mirror(v, "/ch/07/eq/2/g") == ("/ch/08/eq/2/g", 0.8)
    v["/ch/08/eq/2/f"] = 0.9
    assert links.mirror(v, "/ch/08/eq/2/f") == ("/ch/07/eq/2/f", 0.9)   # symmetric
    v["/ch/07/config/name"] = "x"
    assert links.mirror(v, "/ch/07/config/name") is None


def test_server_pushes_link_side_effects(server):  # noqa: F811
    port, state = server
    a, b = Client(port), Client(port)
    for c in (a, b):
        c.send("/xremotenfb")
    state.values["/ch/07/dyn/thr"] = 0.3
    a.send("/config/chlink/7-8", 1)
    got = {m.address: m.args[0] for m in drain(a)}
    assert got["/ch/08/dyn/thr"] == pytest.approx(0.3)                          # side effects reach the originator too
    assert "/config/chlink/7-8" not in got                       # nfb: no echo of the sender's own set
    assert {m.address for m in drain(b)} >= {"/ch/08/dyn/thr", "/config/chlink/7-8"}
    a.send("/ch/07/eq/1/g", 0.8)
    assert {m.address: m.args[0] for m in drain(a)}["/ch/08/eq/1/g"] == pytest.approx(0.8)


def test_lr_groups_and_solo_are_linked():
    v = fresh()
    v["/config/chlink/3-4"] = 1
    v["/ch/03/mix/lr"], v["/ch/03/grp/mute"], v["/ch/04/grp/dca"] = 0, 5, 3
    assert links.mirror(v, "/ch/03/mix/lr") == ("/ch/04/mix/lr", 0)
    assert links.mirror(v, "/ch/03/grp/mute") == ("/ch/04/grp/mute", 5)
    assert links.mirror(v, "/ch/04/grp/dca") == ("/ch/03/grp/dca", 3)
    v["/-stat/solosw/04"] = 1
    assert links.mirror(v, "/-stat/solosw/04") == ("/-stat/solosw/03", 1)
    v["/config/chlink/3-4"] = 0
    assert links.mirror(v, "/-stat/solosw/04") is None


def test_solo_pushes_global_flag(server):  # noqa: F811
    port, state = server
    c = Client(port)
    c.send("/xremotenfb")
    state.values["/config/chlink/3-4"] = 1
    c.send("/-stat/solosw/03", 1)
    got = {m.address: m.args[0] for m in drain(c)}
    assert got["/-stat/solosw/04"] == 1 and got["/-stat/solo"] == 1


def test_bus_solo_linked():
    v = fresh()
    v["/config/buslink/1-2"] = 1
    v["/-stat/solosw/40"] = 1
    assert links.mirror(v, "/-stat/solosw/40") == ("/-stat/solosw/41", 1)
    v["/-stat/solosw/45"] = 1
    v["/config/buslink/5-6"] = 0
    assert links.mirror(v, "/-stat/solosw/45") is None       # pair not linked
    v["/config/buslink/5-6"] = 1
    assert links.mirror(v, "/-stat/solosw/45") == ("/-stat/solosw/44", 1)
    assert links.mirror(v, "/-stat/solosw/17") is None       # aux: no link


def test_bus_link_behaves_like_channel_link():
    """Confirmed on hardware: bus pairs copy odd -> even and reset the pan exactly like channel pairs."""
    v = fresh()
    v.update({"/bus/3/config/color": 5, "/bus/3/eq/1/g": 0.9, "/bus/3/dyn/thr": 0.2, "/bus/3/mix/fader": 0.4,
              "/bus/3/mix/on": 0, "/bus/3/mix/lr": 1, "/bus/3/grp/mute": 2, "/bus/3/config/name": "Mon",
              "/bus/3/mix/pan": 0.3, "/bus/4/mix/pan": 0.6, "/config/buslink/3-4": 1})
    changed = dict(links.apply_link(v, links.Link("bus", 3, "/config/buslink/3-4")))
    for leaf, val in (("config/color", 5), ("eq/1/g", 0.9), ("dyn/thr", 0.2), ("mix/fader", 0.4), ("mix/on", 0),
                      ("mix/lr", 1), ("grp/mute", 2)):
        assert v[f"/bus/4/{leaf}"] == val, leaf
    assert v["/bus/4/config/name"] != "Mon" and "/bus/4/config/name" not in changed       # name is not copied
    assert (v["/bus/3/mix/pan"], v["/bus/4/mix/pan"]) == (0.0, 1.0)
    v["/bus/4/mix/fader"] = 0.7                                                          # even edit reaches the odd one
    assert links.mirror(v, "/bus/4/mix/fader") == ("/bus/3/mix/fader", 0.7)
