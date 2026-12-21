"""Facts about the XR18 confirmed in X-Air Edit and on the console; each one is a catalog or behaviour rule."""
import pytest

from xairsim.state import State
from test_server import CATALOG

P, E = CATALOG.params, CATALOG.enums


def test_enum_orders():
    assert E["color"] == ("OFF", "RD", "GN", "YE", "BL", "MG", "CY", "WH", "OFFi", "RDi", "GNi", "YEi", "BLi", "MGi", "CYi", "WHi")
    assert E["gatemode"] == ("EXP2", "EXP3", "EXP4", "GATE", "DUCK")
    assert E["ipmode"] == ("STATIC", "DHCP")
    assert E["peakhold"] == ("OFF",) + tuple(f"{i}S" for i in range(1, 9))
    assert len(E["insrc"]) == 19 and E["insrc"][16:] == ("L", "R", "OFF")
    assert len(E["routingsrc"]) == 38 and E["routingsrc"][36:] == ("L", "R") and E["routingsrc"][26] == "Bus1"
    assert E["routingsrc"][18:20] == ("Fx1L", "Fx1R") and E["routingsrc"][32:36] == ("Send1", "Send2", "Send3", "Send4")
    assert E["p16src"] == E["routingsrc"] + E["usbmono"] and len(E["p16src"]) == 56
    assert len(E["fxtype"]) == 61 and E["fxtype"][0] == "HALL" and E["fxtype"][55] == "AMP2"
    assert len(E["rtasrc"]) == 33 and E["rtasrc"][21] == "Bus1" and E["rtasrc"][-2:] == ("LR", "MON")
    assert len(E["mainsrc"]) == 11 and E["usbpair"][0] == "U0102" and len(E["usbmono"]) == 18


@pytest.mark.parametrize("path,enum", [("/routing/aux/01/src", "p16src"), ("/routing/p16/16/src", "p16src"),
                                       ("/routing/usb/18/src", "routingsrc"), ("/routing/main/02/src", "mainsrc"),
                                       ("/-stat/rta/source", "rtasrc"), ("/ch/05/config/insrc", "insrc"),
                                       ("/rtn/aux/config/rtnsrc", "usbpair"), ("/rtn/3/config/rtnsrc", "usbpair"),
                                       ("/ch/01/config/rtnsrc", "usbmono"), ("/-prefs/rta/peakhold", "peakhold")])
def test_enum_params(path, enum):
    assert P[path].enum == CATALOG.enums[enum]


@pytest.mark.parametrize("path,kind,lo,hi", [
    ("/config/solo/sourcetrim", "lin", -18, 18), ("/-prefs/rta/decay", "log", 0.25, 16),
    ("/ch/01/automix/weight", "lin", -12, 12), ("/headamp/16/gain", "lin", -12, 60), ("/headamp/17/gain", "lin", -12, 20),
    ("/ch/16/preamp/hpf", "log", 20, 400), ("/bus/1/mix/pan", "lin", -100, 100)])
def test_scales(path, kind, lo, hi):
    c = P[path].codec
    assert (c.kind, c.lo, c.hi) == (kind, lo, hi)


def test_rta_decay_formula():
    c = P["/-prefs/rta/decay"].codec
    for f in (0.0, 0.25, 0.5, 1.0):
        assert c.to_eng(f) == pytest.approx(2.0 ** (6.0 * f - 2.0))


def test_structure():
    absent = ["/bus/1/dyn/insert/on", "/lr/dyn/insert/fxslot", "/lr/dyn/keysrc", "/lr/mix/lr", "/bus/7/mix/fader",
              "/ch/17/config/name", "/-prefs/rta/visibility", "/ch/01/eq/5/f", "/bus/1/eq/7/f", "/dca/5/on", "/ch/01/eq/mode",
              "/ch/01/geq/1k", "/fxsend/1/eq/on", "/config/mute/5"]
    assert not [a for a in absent if a in P]
    present = ["/lr/insert/sel", "/rtn/1/eq/on", "/bus/6/dyn/keysrc", "/-stat/rta/source", "/rtn/aux/eq/4/q", "/lr/eq/6/f",
               "/bus/1/geq/1k25", "/ch/01/dyn/keysrc"]
    assert all(a in P for a in present)
    assert all(P[f"/-stat/solosw/{i:02d}"].status == "" for i in range(22, 40))       # USB return solos
    assert all(P[f"/-stat/solosw/{i:02d}"].status == "" for i in range(51, 55))      # DCA 1-4 solos
    assert P["/-stat/solosw/21"].status == "" and P["/-stat/tape/state"].status == "unused" and P["/headamp/24/gain"].status == "unused"
    assert "/-stat/solosw/55" not in P and P["/-action/updnet"].range == (1, 3)


def test_fx_send_tap_has_no_grp_and_clamps():
    assert P["/ch/01/mix/06/tap"].enum == E["sendtap"] and P["/ch/01/mix/07/tap"].enum == E["sendtapfx"]
    s = State(CATALOG)
    assert s.set("/ch/01/mix/07/tap", 5) == 4                            # GRP is clamped to POST
    assert s.set("/ch/01/mix/06/tap", 5) == 5
    assert s.set("/ch/01/mix/fader", 7) == 1.0 and s.set("/ch/01/mix/fader", "x") is None   # clamped / wrong type ignored


def test_hardware_wire_order_of_prefs():
    from xairsim.nodes import Nodes
    assert Nodes.load().get("/-prefs").leaves[1] == "/-prefs/ponmute"
