"""tools/probe.py nodeorder against the simulator: the simulator's own node layouts must be self-consistent."""
from dataclasses import replace

import probe

from xairsim.catalog import Catalog
from xairsim.nodes import Nodes
from test_server import CATALOG, server  # noqa: F401  (fixture)


def test_nodeorder_dry_run_and_write(server):
    port, state = server
    m = probe.Mixer("127.0.0.1", port, wait=0.2)
    nodes, cat = Nodes.load(), Catalog.load()
    nodes.by_path = {k: replace(n, conf="prior") for k, n in nodes.by_path.items() if n.conf != "partial" and not k.startswith("/fx/")}
    # every layout is probed, except the FX slots: writing /fx/N/type loads the type defaults, so a restore is not exact
    dry = probe.nodeorder(m, nodes, cat, write=False)
    assert "/ch/01/dyn" in dry and "/-prefs" not in dry and "/config/chlink" not in dry
    before = dict(state.values)
    rep = probe.nodeorder(m, nodes, cat, write=True)
    assert rep["/ch/01/dyn"]["ok"] is True, rep["/ch/01/dyn"]
    assert not [p for p, r in rep.items() if r.get("ok") is False or "error" in r], rep
    assert state.values == before or all(
        state.values[k] == before[k] or (state.values[k] != state.values[k]) for k in before)  # restored (NaN-safe)


def test_nodeorder_prefs_include_all(server):
    """/-prefs is skipped by default (side effects) and probed with include_all; its wire order is not alphabetical."""
    port, state = server
    m = probe.Mixer("127.0.0.1", port, wait=0.2)
    nodes, cat = Nodes.load(), Catalog.load()
    nodes.by_path = {"/-prefs": replace(nodes.by_path["/-prefs"], conf="prior")}
    assert probe.nodeorder(m, nodes, cat, write=False) == {}
    rep = probe.nodeorder(m, nodes, cat, write=True, include_all=True)
    assert rep["/-prefs"]["ok"] is True, rep
    assert nodes.by_path["/-prefs"].leaves[:3] == ("/-prefs/clockrate", "/-prefs/ponmute", "/-prefs/usbifcmode")
