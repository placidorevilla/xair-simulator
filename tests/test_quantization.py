"""Floats are kept on the console's grid (rounded to the nearest step), and the source lists have the measured limits."""
import pytest

from xairsim.catalog import Catalog
from xairsim.state import State

CATALOG = Catalog.load()
P = CATALOG.params


def grid(path, k):
    return P[path].coerce(k / (P[path].steps - 1))


@pytest.mark.parametrize("path,steps", [
    ("/ch/01/mix/fader", 1024), ("/bus/3/mix/fader", 1024), ("/lr/mix/fader", 1024), ("/dca/2/fader", 1024),
    ("/ch/01/mix/01/level", 161), ("/rtn/2/mix/10/level", 161), ("/ch/01/mix/pan", 101), ("/ch/01/mix/03/pan", 101),
    ("/ch/01/eq/1/f", 201), ("/ch/01/eq/1/g", 121), ("/ch/01/eq/1/q", 72), ("/ch/01/gate/filter/f", 201),
    ("/ch/01/preamp/hpf", 101), ("/ch/01/preamp/rtntrim", 145), ("/headamp/01/gain", 145),
    ("/ch/01/dyn/attack", 121), ("/ch/01/dyn/hold", 101), ("/ch/01/dyn/release", 101), ("/ch/01/dyn/thr", 121),
    ("/ch/01/dyn/knee", 6), ("/ch/01/dyn/mgain", 49), ("/ch/01/dyn/mix", 51), ("/ch/01/gate/thr", 161),
    ("/ch/01/gate/range", 58), ("/ch/01/automix/weight", 49), ("/config/solo/dimatt", 41), ("/-prefs/rta/decay", 19),
    ("/config/solo/level", 161), ("/config/solo/sourcetrim", 73), ("/headamp/17/gain", 65), ("/bus/1/geq/1k", 61), ("/lr/geq/20", 61)])
def test_measured_step_counts(path, steps):
    assert P[path].steps == steps


def test_grid_points_are_stable_and_ends_are_kept():
    for path in ("/ch/01/mix/fader", "/ch/01/mix/01/level", "/ch/01/eq/1/f", "/ch/01/dyn/knee"):
        n = P[path].steps
        assert P[path].coerce(0.0) == 0.0 and P[path].coerce(1.0) == 1.0
        for k in (1, n // 3, n - 2):
            v = grid(path, k)
            assert P[path].coerce(v) == v


def test_rounds_to_nearest_like_the_console():
    # dB strings of the scene check, as floats of the fader law: -8.32 dB = 0.5420 -> step 554, -8.31 dB = 0.54225 -> 555
    f = P["/ch/01/mix/fader"]
    assert f.coerce(0.5420) == pytest.approx(554 / 1023) and f.coerce(0.54225) == pytest.approx(555 / 1023)
    s = P["/ch/01/mix/01/level"]                      # 161 steps: -8.37 dB -> 87, -8.38 dB -> 86
    assert s.coerce((-8.37 + 30) / 40) == pytest.approx(87 / 160) and s.coerce((-8.38 + 30) / 40) == pytest.approx(86 / 160)


def test_unity_and_factory_values_are_on_the_grid():
    assert P["/ch/01/mix/fader"].coerce(0.75) == pytest.approx(0.749756, abs=1e-6)     # what the console reports for 0 dB
    for p in P.values():
        if p.steps and isinstance(p.default, float):
            x = p.default * (p.steps - 1)
            assert abs(x - round(x)) < 2e-3, p.path


def test_state_set_stores_the_grid_value():
    st = State(CATALOG, "Q")
    assert st.set("/ch/01/mix/fader", 0.7501) == pytest.approx(0.749756, abs=1e-6)
    assert st.set("/ch/01/dyn/knee", 0.33) == pytest.approx(0.4)             # 6 steps: 0, .2, .4, ...
    assert st.set("/ch/01/mix/pan", 0.504) == pytest.approx(0.5)
    assert st.set("/config/solo/sourcetrim", 0.51) == pytest.approx(37 / 72)       # 73 steps


def test_other_floats_are_not_quantized():
    assert P["/ch/01/eq/1/type"].steps is None and P["/headamp/18/gain"].steps is None   # unused addresses keep the value as sent
    assert P["/headamp/18/gain"].coerce(0.7501) == pytest.approx(0.7501)


def test_source_lists():
    p16, usb = P["/routing/p16/05/src"], P["/routing/usb/05/src"]
    assert p16.int_limits() == (0, 55) and usb.int_limits() == (0, 37)
    assert p16.coerce(60) == 55 and usb.coerce(40) == 37 and p16.enum[38] == "U01" and p16.enum[55] == "U18"
    assert P["/routing/aux/01/src"].int_limits() == (0, 55) and P["/routing/aux/06/src"].enum[50] == "U13"


def test_fx_type_is_labelled_with_the_codes():
    t = P["/fx/1/type"]
    assert t.int_limits() == (0, 60) and t.enum[16] == "DIMC" and t.enum[55] == "AMP2"
    assert t.enum == tuple(e["code"] for e in CATALOG.fx_types)
