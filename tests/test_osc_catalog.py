import struct

import yaml

import build_catalog as bc
from xairsim import osc


def test_osc_roundtrip():
    raw = osc.encode("/ch/01/config/name", "Kick", 3, 0.5, b"\x01\x02\x03")
    m = osc.decode(raw)[0]
    assert m.address == "/ch/01/config/name" and m.tags == "sifb"
    assert m.args == ["Kick", 3, 0.5, b"\x01\x02\x03"] and len(raw) % 4 == 0


def test_osc_query_and_known_bytes():
    assert osc.encode("/xinfo") == b"/xinfo\0\0,\0\0\0"
    assert osc.decode(b"/xinfo\0\0")[0].args == []          # missing type tag string


def test_osc_bundle():
    inner = osc.encode("/a", 1)
    bundle = b"#bundle\0" + b"\0" * 8 + struct.pack(">i", len(inner)) + inner
    assert osc.decode(bundle)[0].args == [1]


def test_expand():
    assert bc.expand("/x/{01..03}") == ["/x/01", "/x/02", "/x/03"]
    assert bc.expand("/x/{1..2,aux}/{a,b}") == [f"/x/{n}/{s}" for n in ("1", "2", "aux") for s in "ab"]
    assert bc.expand("/u/{001..002}")[0] == "/u/001"


def test_catalog_is_fresh_and_sane():
    text, n = bc.build()
    assert bc.OUT.read_text() == text, "run tools/build_catalog.py"
    cat = yaml.safe_load(text)
    paths = {p["path"] for p in cat["params"]}
    assert len(paths) == n == cat["meta"]["param_count"]
    for p in ("/ch/16/mix/10/level", "/bus/6/eq/6/g", "/lr/mix/fader", "/rtn/aux/eq/on",
              "/headamp/16/phantom", "/fx/4/par/64", "/config/chlink/15-16"):
        assert p in paths, p
    assert "/bus/grp/dca" not in paths and not set(cat["candidates"]) & paths


def test_observed_defaults_applied():
    entries = [{"path": "/a", "source": "doc"}, {"path": "/b", "source": "doc"}]
    bc.apply_defaults(entries, {"/a": 0.25})
    assert entries[0] == {"path": "/a", "source": "hw", "default": 0.25}
    assert entries[1]["source"] == "doc"


def test_osc_unpadded_packet_from_xair_edit_discovery():
    m = osc.decode(b"/xinfo")[0]          # raw 6-byte packet sent by X-Air Edit discovery
    assert m.address == "/xinfo" and m.args == []
