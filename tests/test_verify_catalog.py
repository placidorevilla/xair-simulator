"""The generated catalog must agree with the observed factory values (types, limits, existence)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import verify_catalog  # noqa: E402
from xairsim.catalog import Catalog  # noqa: E402


def test_catalog_matches_observed_values():
    probe = verify_catalog.load_observed()
    r = verify_catalog.check(Catalog.load(), probe)
    assert not (r["unanswered"] or r["tag"] or r["range"] or r["unknown"]), r
    assert r["ok"] > 3500
