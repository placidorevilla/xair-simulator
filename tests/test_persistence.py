import json
from pathlib import Path
import math

from xairsim import persistence
from xairsim.catalog import Catalog
from xairsim.state import State

CATALOG = Catalog.load()


def test_roundtrip_values_and_snapshots(tmp_path):
    a = State(CATALOG, "A")
    a.set("/ch/01/mix/fader", 0.5)
    a.set("/ch/01/config/name", "Kick")
    a.set("/-snap/name", "Show")
    a.snap_save(3)
    a.set("/ch/01/mix/fader", 0.9)
    f = tmp_path / "state.json"
    persistence.save_file(a, f)
    b = State(CATALOG, "B")
    assert persistence.load_file(b, f) > 3000
    assert b.get("/ch/01/mix/fader") == a.get("/ch/01/mix/fader") and b.get("/ch/01/config/name") == "Kick"
    assert b.snapshots[3]["name"] == "Show"
    assert b.snap_load(3) and abs(b.get("/ch/01/mix/fader") - 0.5) < 1 / 1023
    unused = [p for p, v in a.values.items() if isinstance(v, float) and math.isnan(v)]
    assert unused and all(math.isnan(b.get(p)) for p in unused)     # unused FX slots stay NaN


def test_tolerates_stale_file(tmp_path):
    a = State(CATALOG)
    data = persistence.dump(a)
    data["values"]["/does/not/exist"] = 1
    data["values"]["/ch/01/mix/fader"] = "wrong type"
    f = tmp_path / "s.json"
    f.write_text(json.dumps(data))
    b = State(CATALOG)
    default = b.get("/ch/01/mix/fader")
    assert persistence.load_file(b, f) > 3000 and b.get("/ch/01/mix/fader") == default
    assert persistence.load_file(b, tmp_path / "missing.json") == 0


def test_default_state_path(tmp_path):
    sub = lambda env, plat: persistence.default_state_path("XR18", env, plat, tmp_path)
    assert sub({"XDG_STATE_HOME": "/x/state"}, "linux") == Path("/x/state/xairsim/state-xr18.json")
    assert sub({}, "linux") == tmp_path / ".local/state/xairsim/state-xr18.json"
    assert sub({"XDG_STATE_HOME": "relative"}, "linux") == tmp_path / ".local/state/xairsim/state-xr18.json"   # invalid per XDG spec
    assert sub({}, "darwin") == tmp_path / "Library/Application Support/xairsim/state-xr18.json"
    assert sub({"LOCALAPPDATA": "C:/L"}, "win32") == Path("C:/L/xairsim/state-xr18.json")
    assert sub({}, "win32") == tmp_path / "AppData/Local/xairsim/state-xr18.json"


def test_save_creates_directories(tmp_path):
    f = tmp_path / "a" / "b" / "state.json"
    persistence.save_file(State(CATALOG), f)
    assert f.exists()


def test_reload_reports_changes_and_replaces_snapshots(tmp_path):
    a = State(CATALOG)
    f = tmp_path / "s.json"
    persistence.save_file(a, f)
    b = State(CATALOG)
    b.set("/ch/01/mix/fader", 0.1)
    b.snap_save(5)
    changed = persistence.reload_file(b, f)
    assert "/ch/01/mix/fader" in changed and b.get("/ch/01/mix/fader") == a.get("/ch/01/mix/fader")
    assert 5 not in b.snapshots


def test_reload_failure_keeps_state(tmp_path):
    b = State(CATALOG)
    b.set("/ch/01/mix/fader", 0.1)
    f = tmp_path / "bad.json"
    f.write_text("{not json")
    try:
        persistence.reload_file(b, f)
        assert False
    except ValueError:
        pass
    assert abs(b.get("/ch/01/mix/fader") - 0.1) < 1 / 1023
    assert persistence.quarantine(f).name == "bad.json.corrupt" and not f.exists()
