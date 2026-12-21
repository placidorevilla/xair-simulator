"""FX parameters are kept on the grid of the selected effect type, strings are cut to the console's limits."""
import pytest

from xairsim.catalog import Catalog
from xairsim.state import State

CATALOG = Catalog.load()
P = CATALOG.params
TYPES = {t["id"]: t for t in CATALOG.fx_types}


def fresh(type_id=None, slot=1):
    s = State(CATALOG)
    if type_id is not None:
        s.set(f"/fx/{slot}/type", type_id)
        s.after_set(f"/fx/{slot}/type")
    return s


def test_every_float_fx_parameter_has_a_grid():
    for t in CATALOG.fx_types:
        for i, (tag, p) in enumerate(zip(t["tags"], t["params"]), 1):
            if tag == "f":
                assert isinstance(p.get("steps"), int) and p["steps"] >= 2, (t["code"], i, p["name"])
            else:
                assert "steps" not in p, (t["code"], i, p["name"])


def test_measured_defaults_are_on_the_grid():
    """Measured factory values sit on the grid (the 4-decimal snapping of the seven 3000-step delay times aside)."""
    for t in CATALOG.fx_types:
        for i, (tag, p, d) in enumerate(zip(t["tags"], t["params"], t["defaults"]), 1):
            if tag == "f":
                n = p["steps"] - 1
                assert abs(d * n - round(d * n)) <= max(1e-3, 1e-4 * n), (t["code"], i, p["name"], d, p["steps"])


@pytest.mark.parametrize("type_id,par,steps", [
    (0, 1, 101), (0, 2, 51), (0, 3, 50), (0, 6, 49), (0, 12, 21),    # HALL: pre delay, decay, size, level, mod speed
    (21, 1, 3000), (10, 2, 3000), (27, 1, 61), (38, 3, 51)])
def test_fx_parameter_snaps_to_the_grid_of_its_type(type_id, par, steps):
    s = fresh(type_id)
    assert TYPES[type_id]["params"][par - 1]["steps"] == steps
    path = f"/fx/1/par/{par:02d}"
    k = steps // 3
    target = k / (steps - 1)
    half = 0.4 / (steps - 1)                       # less than half a step away: rounds back to the grid point
    for off in (-half, 0.0, half):
        assert s.set(path, target + off) == pytest.approx(target, abs=1e-6)
    assert s.set(path, -1.0) == 0.0 and s.set(path, 7.0) == 1.0


def test_fx_grid_follows_the_selected_type_not_the_slot():
    s = fresh(0)                                    # HALL: par/02 decay, 51 steps
    assert s.set("/fx/1/par/02", 0.503) == pytest.approx(0.5)
    s.set("/fx/1/type", 21)                         # D/RV: par/02 is an integer slot (enum), par/01 is 3000 steps
    s.after_set("/fx/1/type")
    assert s.set("/fx/1/par/01", 0.50003) == pytest.approx(1500 / 2999, abs=1e-6)
    assert s.set("/fx/1/par/02", 3.4) == 3          # integers are not snapped


def test_gate_decay_is_linear_and_combinator_sbc_speed_is_1_to_10():
    gate = TYPES[8]["params"][1]
    assert gate["name"] == "decay" and gate["scale"] == {"kind": "lin", "min": 140, "max": 1000}
    assert TYPES[8]["defaults"][1] == pytest.approx((312 - 140) / 860, abs=1e-4)          # 312 ms
    for tid, idx in ((39, 7), (40, 7), (40, 36)):
        p = TYPES[tid]["params"][idx - 1]
        assert p["name"].startswith("sbc speed") and p["scale"] == {"kind": "lin", "min": 1, "max": 10} and p["steps"] == 10
        assert 1 + TYPES[tid]["defaults"][idx - 1] * 9 == pytest.approx(5, abs=1e-6)       # speed 5


@pytest.mark.parametrize("path,limit", [
    ("/ch/01/config/name", 16), ("/bus/1/config/name", 16), ("/dca/1/config/name", 16), ("/rtn/1/config/name", 16),
    ("/lr/config/name", 16), ("/-prefs/name", 24), ("/-snap/name", 31), ("/-snap/05/name", 31),
    ("/-snap/05/scope", 59), ("/-prefs/ap/ssid", 32), ("/-prefs/is/ssid", 32), ("/-prefs/ap/key", 13),
    ("/-prefs/is/key", 64), ("/-action/setclock", 14), ("/-stat/tape/file", 256), ("/-stat/usb/path", 256),
    ("/-stat/usb/001/name", 128), ("/-stat/usb/200/name", 128), ("/-stat/networks/01/ssid", 32),
    ("/-snapstore/name", 31)])
def test_string_limit_in_the_catalog_and_on_a_write(path, limit):
    p = P[path]
    assert p.maxlen == limit
    assert p.coerce("x" * (limit + 10)) == "x" * limit
    assert p.coerce("x" * limit) == "x" * limit and p.coerce("") == "" and p.coerce(3) is None


def test_every_other_string_leaf_has_no_limit_by_accident():
    """Strings without a limit are the ones nobody documented; this list changes only on purpose."""
    free = sorted(p for p, v in P.items() if v.type == "s" and v.maxlen is None)
    assert free == ["/-snapstore/01/scope"] or all(p.startswith("/-snapstore/") for p in free), free


def test_state_set_truncates_strip_and_system_names():
    s = fresh()
    assert s.set("/ch/01/config/name", "A" * 30) == "A" * 16 and s.get("/ch/01/config/name") == "A" * 16
    assert s.set("/-prefs/name", "B" * 40) == "B" * 24 and s.name == "B" * 24
    assert s.set("/-snap/name", "C" * 40) == "C" * 31


def test_stat_enums():
    assert CATALOG.enums["netstat"] == ("LAN", "IS", "AP") and P["/-stat/netmode"].enum == CATALOG.enums["netstat"]
    assert CATALOG.enums["netmode"] == ("STATIC", "DHCP", "DHCPS") and P["/-prefs/lan/mode"].enum == CATALOG.enums["netmode"]
    k = CATALOG.enums["keysolo"]
    assert len(k) == 40 and k[0] == "OFF" and k[1] == "G01" and k[16] == "G16" and k[17] == "D01" and k[32] == "D16" \
        and k[33] == "DB1" and k[38] == "DB6" and k[39] == "DLR" and P["/-stat/keysolo"].enum == k
