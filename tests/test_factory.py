"""Factory defaults (initall) and the FX type tables."""
import math

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import verify_catalog  # noqa: E402
from xairsim.catalog import Catalog
from xairsim.fx import FxTypes
from xairsim.state import State

from test_server import Client, server  # noqa: F401  (fixture)
from test_links import drain

CAT = Catalog.load()


def test_factory_values():
    v = State(CAT).values
    assert v["/ch/01/mix/fader"] == 0.0 == v["/lr/mix/fader"] and v["/bus/1/mix/fader"] > 0.74   # reset: strips at -inf
    assert v["/ch/05/mix/on"] == 1
    assert all(v[f"/config/chlink/{a}-{a + 1}"] == 0 for a in range(1, 16, 2))
    assert all(v[f"/config/buslink/{a}-{a + 1}"] == 0 for a in (1, 3, 5))
    assert v["/headamp/09/gain"] == v["/headamp/02/gain"] and v["/ch/03/config/name"] == ""
    assert [v[f"/fx/{n}/type"] for n in range(1, 5)] == [7, 0, 26, 16]
    assert v["/ch/01/mix/01/tap"] != v["/ch/01/mix/07/tap"]          # per-send values stay per send


def test_fx_types_table():
    fx = FxTypes(CAT.fx_types)
    assert sorted(fx.by_id) == list(range(61))
    assert all(set(e["tags"]) <= set("if") and len(e["tags"]) <= 64 for e in fx.by_id.values())
    assert fx.tags(16).startswith("iiiiiii-") and len(fx.tags(16)) == 64
    d = fx.defaults(55)
    assert len(d) == 64 and not math.isnan(d[17]) and math.isnan(d[18])


def test_fx_tables_agree_with_observed_factory_values():
    """The 4 factory slots (types 7/0/26/16) must match the table: tags and NaN for unused slots."""
    probe, fx = verify_catalog.load_observed(), FxTypes(CAT.fx_types)
    for n in range(1, 5):
        tags = fx.tags(probe[f"/fx/{n}/type"][1][0])
        for i, t in enumerate(tags, 1):
            got_tag, (got,) = probe[f"/fx/{n}/par/{i:02d}"]
            assert (t == "-" and math.isnan(got)) or (t == got_tag), (n, i)


def test_initall_restores_factory_keeps_device_settings(server):  # noqa: F811
    port, state = server
    c = Client(port)
    c.send("/xremote")
    state.values["/-prefs/name"] = state.name = "Keep"
    for path, val in (("/ch/01/mix/fader", 0.1), ("/ch/01/config/name", "Kick"), ("/config/chlink/1-2", 1),
                      ("/fx/1/type", 20)):
        c.send(path, val)
    drain(c)
    c.send("/-action/initall", 1)
    pushed = {m.address: m.args for m in drain(c)}
    assert state.get("/ch/01/mix/fader") == 0.0 and state.get("/ch/01/config/name") == ""
    assert state.get("/config/chlink/1-2") == 0 and state.get("/fx/1/type") == 7 and state.name == "Keep"
    assert pushed["/ch/01/mix/fader"][0] == state.get("/ch/01/mix/fader")


def test_fx_type_change_loads_defaults_and_types(server):  # noqa: F811
    port, state = server
    c, other = Client(port), Client(port)
    other.send("/xremote")
    c.ask("/fx/2/type")
    drain(other)
    c.send("/fx/2/type", 16)                                    # DIMC: seven ints
    pushed = {m.address: m.args[0] for m in drain(other)}
    assert pushed["/fx/2/type"] == 16 and pushed["/fx/2/par/01"] == 1
    assert math.isnan(pushed["/fx/2/par/08"])
    drain(c)                                                    # echo of its own set (no /xremotenfb)
    node = c.ask("/fx/2/par")
    assert node.tags == "iiiiiii" + "f" * 57 and math.isnan(node.args[7])
    assert c.ask("/fx/2/par/03", 1).args == [1]            # was 0
    assert c.ask("/fx/2/par/08", 0.3) is None                   # unused slot: rejected
    c.send("/fx/2/type", 0)                                      # HALL: all floats again
    drain(c)
    assert c.ask("/fx/2/par/01", 7.0).args == [1.0]             # clamped


def test_initall_keeps_the_snapshot_library(server):  # noqa: F811
    port, state = server
    c = Client(port)
    c.send("/xremote")
    c.send("/-snap/name", "Show")
    c.send("/ch/01/mix/fader", 0.3)
    c.send("/-snap/save", 3)
    drain(c)
    saved = {p: state.get(p) for p in ("/-snap/03/name", "/-snapstore/03/scope", "/-snap/index", "/-snap/name")}
    assert saved["/-snap/03/name"] == "Show"
    c.send("/-action/initall", 1)
    drain(c)
    assert {p: state.get(p) for p in saved} == saved and 3 in state.snapshots
    assert c.ask("/-snap/03/name").args == ["Show"]
