"""tools/fx_defaults.py against the simulator: every type's defaults equal the catalog and the slot is restored."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import fx_defaults  # noqa: E402
import scope_probe  # noqa: E402
from test_server import server  # noqa: F401,E402

from xairsim.catalog import Catalog  # noqa: E402


def test_run_reads_every_type_and_restores_the_slot(server):  # noqa: F811
    port, state = server
    cat = Catalog.load()
    before = {p: state.get(p) for p in ("/fx/2/type", "/fx/2/par/01", "/fx/2/par/02")}
    mx = scope_probe.Mixer("127.0.0.1", port, quiet=0.15, rate=4000)
    res = fx_defaults.run(mx, 2, fx_defaults.parse_types("0-60", cat), log=lambda *_: None)
    assert len(res["types"]) == 61
    assert fx_defaults.check(res, cat) == []
    assert {p: state.get(p) for p in before} == before


def test_check_reports_differences():
    cat = Catalog.load()
    t = cat.fx_types[0]
    res = {"slot": 1, "types": {t["id"]: {"tags": t["tags"], "values": [v + 0.1 for v in t["defaults"]]},
                                 61: {"tags": "f", "values": [0.5]}}}
    problems = fx_defaults.check(res, cat)
    assert len(problems) == 2 and "differ" in problems[0] and "not in the catalog" in problems[1]


def test_parse_types():
    cat = Catalog.load()
    assert fx_defaults.parse_types("7,26,3-5", cat) == [7, 26, 3, 4, 5]
    assert len(fx_defaults.parse_types("", cat)) == 61
