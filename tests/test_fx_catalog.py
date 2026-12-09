"""FX parameter metadata (`fx_types[].params`) in the generated catalog."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_catalog_carries_parameter_metadata():
    cat = yaml.safe_load((ROOT / "src/xairsim/data/xr18-catalog.yaml").read_text())
    done = [t for t in cat["fx_types"] if "params" in t]
    assert done
    for t in done:
        assert len(t["params"]) == len(t["tags"])
        for p, tag in zip(t["params"], t["tags"]):
            if p.get("status") or p.get("verify"):
                continue
            assert ("scale" in p) == (tag == "f") and ("enum" in p) == (tag == "i"), (t["id"], p)
            if "enum" in p:
                assert p["enum"] in cat["enums"]
