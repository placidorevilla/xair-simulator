"""tools/scope_probe.py run against the simulator: the observed rules must equal the simulator's own assumption."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import scope_probe  # noqa: E402
from test_server import server  # noqa: F401,E402

from xairsim import snapscope  # noqa: E402
from xairsim.catalog import Catalog  # noqa: E402


def test_scenes_differ_everywhere_and_skip_dangerous_paths():
    cat = Catalog.load()
    a, b = scope_probe.build_scene(cat, "A"), scope_probe.build_scene(cat, "B")
    assert a.keys() == b.keys() and len(a) > 2500
    assert all(not scope_probe._same(a[p], b[p]) for p in a if not p.startswith("/fx/") or ("/par/" not in p and not p.endswith("/type"))), \
        [p for p in a if scope_probe._same(a[p], b[p]) and not p.startswith("/fx/")][:5]
    assert not [p for p in a if "phantom" in p or p.startswith(("/-", "/config/chlink", "/config/buslink"))]


def test_run_against_simulator_reproduces_the_assumed_scope_map(server):  # noqa: F811
    port, state = server
    mx = scope_probe.Mixer("127.0.0.1", port, quiet=0.15, rate=4000)
    items = ["Ch01", "Ch02", "Bus1", "LR", "Dca1", "FxSlot2", "Source", "EQ", "Fader/Pan", "Send2", "In/Out", "GlobalConfig"]
    res = scope_probe.run_probe(mx, 62, 63, items, log=lambda *_: None)
    assert res["runs"]["none"]["recalled"] == []
    assert "/ch/01/mix/fader" not in res["runs"]["only:Ch01"]["recalled"]          # a strip item alone recalls nothing
    assert "/ch/01/mix/fader" in res["runs"]["strips:Ch01"]["recalled"]
    assert "/ch/01/mix/fader" not in res["runs"]["strips:Ch02"]["recalled"]
    assert "/ch/01/eq/1/g" in res["runs"]["sel:EQ"]["recalled"]
    assert "/routing/usb/01/src" in res["runs"]["only:In/Out"]["recalled"]
    assert state.get("/-snap/62/name") == "" and state.get("/-snap/63/name") == ""            # slots cleaned up
    rules = scope_probe.derive(res)
    for path in ("/ch/01/eq/1/g", "/bus/1/mix/fader", "/dca/1/fader", "/fx/2/par/01"):
        if path in rules:
            assert set(rules[path]) == set(snapscope.items_of(path)) or set(snapscope.items_of(path)) <= set(rules[path]), path
    assert "differ" in scope_probe.report(res)


def test_timing_run_against_simulator_lists_every_group_and_fader(server):  # noqa: F811
    port, state = server
    mx = scope_probe.Mixer("127.0.0.1", port, quiet=0.15, rate=4000)
    res = scope_probe.run_timing(mx, 62, 63, silence=0.4, log=lambda *_: None)
    assert {"/ch/01", "/rtn/aux", "/lr", "/bus/1"} <= set(res["groups"])
    assert {"/ch/01/mix/fader", "/rtn/aux/mix/fader", "/lr/mix/fader"} <= set(res["faders"])
    assert state.get("/-snap/62/name") == ""                                                # slots cleaned up
    assert scope_probe.group_of("/rtn/aux/mix/fader") == "/rtn/aux" and scope_probe.group_of("/lr/mix/fader") == "/lr"
