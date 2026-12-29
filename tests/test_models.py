"""The consoles of the X-Air family: XR18 is measured, the others are derived from it (docs/MODELS.md)."""
import socket

import pytest
import yaml

from xairsim import models, osc, persistence
from xairsim.catalog import Catalog
from xairsim.nodes import Nodes
from xairsim.server import XairServer
from xairsim.state import State

ALL = list(models.load_all())


def cat(model):
    return Catalog.load(model=model)


def test_family_is_complete():
    assert ALL == ["XR18", "X18", "MR18", "XR16", "XR12", "MR12"]
    assert [m for m, v in models.load_all().items() if v.measured] == ["XR18"]


def test_unknown_model_is_rejected():
    with pytest.raises(ValueError, match="unknown model"):
        Catalog.load(model="X32")


def test_model_name_is_case_insensitive():
    assert Catalog.load(model="xr12").model.id == "XR12"


def test_reference_is_untouched():
    raw = yaml.safe_load(open(models.__file__.replace("models.py", "data/xr18-catalog.yaml")))
    c = cat("XR18")
    assert list(c.params) == [p["path"] for p in raw["params"]]
    assert all(p.status == "unused" for p in c.params.values() if "unused" in (p.status,)) and \
        sum(p.status == "unused" for p in c.params.values()) == sum(p.get("status") == "unused" for p in raw["params"])


@pytest.mark.parametrize("model", ALL)
def test_every_model_has_the_full_address_tree(model):
    """All consoles share the DSP: X-Air Edit asks an XR12 for /ch/13 and an XR16 for /headamp/09, so nothing is removed."""
    p = cat(model).params
    assert set(p) == set(cat("XR18").params)
    for path in ("/ch/16/mix/fader", "/headamp/16/gain", "/routing/aux/06/src", "/config/chlink/15-16", "/lr/mix/fader",
                 "/bus/6/mix/fader", "/rtn/aux/mix/fader", "/rtn/4/mix/fader", "/fx/4/type", "/dca/4/fader",
                 "/config/buslink/5-6", "/-snap/64/name", "/-stat/solosw/16"):
        assert path in p, path
    assert len([k for k in p if k.startswith("/config/chlink/")]) == 8
    assert p["/ch/16/mix/fader"].status == "" and p["/headamp/16/gain"].status == ""


def test_missing_hardware_is_marked_unused():
    xr12, xr18 = cat("XR12").params, cat("XR18").params
    assert xr12["/routing/usb/03/src"].status == "unused" and xr12["/-prefs/usbifcmode"].status == "unused"
    assert xr12["/ch/01/config/rtnsrc"].status == "unused" and xr12["/routing/p16/01/src"].status == "unused"
    assert xr12["/-stat/solosw/22"].status == "unused" and xr12["/-stat/solosw/39"].status == "unused"
    assert xr12["/-stat/solosw/21"].status == "" and xr12["/-stat/solosw/40"].status == "" and xr18["/-stat/solosw/22"].status == ""
    assert xr18["/routing/usb/01/src"].status == "" and xr18["/routing/p16/01/src"].status == ""


@pytest.mark.parametrize("model,ultranet", [("XR18", True), ("X18", True), ("MR18", True), ("XR16", False), ("XR12", False), ("MR12", False)])
def test_ultranet_models(model, ultranet):
    assert models.get(model).ultranet is ultranet
    assert (cat(model).params["/routing/p16/01/src"].status == "") is ultranet


@pytest.mark.parametrize("model", ALL)
def test_every_model_has_wifi(model):
    """No Wi-Fi flag: the access point / infrastructure leaves are real everywhere."""
    p = cat(model).params
    assert p["/-prefs/ap/ssid"].status == "" and p["/-prefs/is/ssid"].status == "" and p["/-action/wlanscan"].status == ""


@pytest.mark.parametrize("model", ALL)
def test_usb_audio_and_usb_host_exclude_each_other(model):
    m = models.get(model)
    assert m.usb_host is (not m.usb_audio)
    assert not hasattr(m, "wifi")


def test_meta_and_defaults():
    c = cat("XR16")
    assert c.meta["model"] == "XR16" and c.meta["derived"] is True and c.meta["param_count"] == len(c.params)
    assert cat("XR18").meta["derived"] is False
    assert c.params["/-prefs/name"].default == "XR16"
    assert c.params["/-prefs/ap/ssid"].default.startswith("XR16-")
    assert cat("XR18").params["/-prefs/name"].default == "XR18"


def test_export_is_a_loadable_catalog():
    exported = cat("XR12").export()
    assert exported["meta"]["model"] == "XR12" and len(exported["params"]) == len(cat("XR12").params)
    assert exported["params"] == yaml.safe_load(yaml.safe_dump(exported))["params"]


def test_nodes_cover_the_strips_every_model_answers():
    """The node layouts are the same on every model (X-Air Edit asks an XR12 for /ch/16/config)."""
    nodes = Nodes.load()
    for path in ("/ch/16/config", "/ch/13/automix", "/ch/13/mix/01", "/routing/aux/06", "/config/chlink"):
        assert nodes.get(path) is not None, path
    assert len(nodes.get("/config/chlink").tags) == 8


def test_state_name_defaults_to_model():
    assert State(cat("MR12")).name == "MR12-sim"
    assert State(cat("XR18")).name == "XR18-sim"


def test_state_file_per_model():
    f = lambda model: persistence.default_state_path(model, env={"XDG_STATE_HOME": "/s"}, platform="linux")
    assert f("XR18").as_posix() == "/s/xairsim/state-xr18.json"
    assert f("XR12").as_posix() == "/s/xairsim/state-xr12.json"


class FakeTransport:
    def __init__(self):
        self.sent = []

    def sendto(self, data, addr):
        self.sent.append(osc.decode(data)[0])


@pytest.mark.parametrize("model", ALL)
def test_server_answers_with_its_model(model):
    srv = XairServer(State(cat(model)))
    srv.transport = FakeTransport()
    srv.datagram_received(osc.encode("/xinfo"), ("127.0.0.1", 40000))
    srv.datagram_received(osc.encode("/info"), ("127.0.0.1", 40000))
    first, second = srv.transport.sent
    assert first.address == "/xinfo" and first.args[2] == model and first.args[3] == "1.26"
    assert second.args[2] == model


@pytest.mark.parametrize("model", ["XR12", "XR16"])
def test_strips_the_console_lacks_are_still_answered(model):
    srv = XairServer(State(cat(model)))
    srv.transport = FakeTransport()
    addr = ("127.0.0.1", 40000)
    for path in ("/ch/13/mix/fader", "/ch/13/config", "/ch/16/eq/1", "/headamp/16/gain", "/routing/aux/06"):
        srv.datagram_received(osc.encode(path), addr)
    assert [m.address for m in srv.transport.sent] == ["/ch/13/mix/fader", "/ch/13/config", "/ch/16/eq/1",
                                                       "/headamp/16/gain", "/routing/aux/06"]


@pytest.mark.parametrize("model,host", [("XR18", False), ("X18", False), ("MR18", False), ("XR16", True), ("XR12", True), ("MR12", True)])
def test_usb_stick_exists_only_with_a_usb_host_port(model, host):
    """XR12/XR16 have a USB host port: the recorder leaves are real there (X-Air Edit polls them), a leftover elsewhere."""
    p = cat(model).params
    stick = [k for k in p if k.startswith(("/-stat/tape/", "/-stat/usb")) or k == "/-prefs/playnext"]
    assert "/-stat/tape/state" in stick and "/-stat/usb/count" in stick and "/-prefs/playnext" in stick
    assert all((p[k].status == "") == host for k in stick), model
    assert models.get(model).usb_host is host


def test_stat_nodes_layout():
    """Measured on an XR18 (which has no USB stick): the same nodes exist on every model."""
    nodes = Nodes.load()
    stat = nodes.get("/-stat")
    assert stat.leaves == tuple(f"/-stat/{n}" for n in ("solo", "keysolo", "autosave", "netmode", "usbmounted")) and stat.tags == "iiiii"
    tape = nodes.get("/-stat/tape")
    assert tape.leaves == tuple(f"/-stat/tape/{n}" for n in ("state", "file", "etime", "rtime")) and tape.tags == "isii"
    usb = nodes.get("/-stat/usb")
    assert usb.leaves == ("/-stat/usb/path", "/-stat/usb/count") and usb.tags == "si"


@pytest.mark.parametrize("model", ALL)
def test_stat_nodes_are_answered_by_the_server(model):
    srv = XairServer(State(cat(model)))
    srv.transport = FakeTransport()
    for path in ("/-stat", "/-stat/usb", "/-stat/tape"):
        srv.datagram_received(osc.encode(path), ("127.0.0.1", 40000))
    stat, usb, tape = srv.transport.sent
    stick = models.get(model).usb_host                                        # a demo stick is in
    assert (stat.address, stat.args) == ("/-stat", [0, 0, 1, 1, int(stick)])  # without one: as the real XR18 answers
    assert (usb.address, usb.args) == ("/-stat/usb", ["", 5 if stick else 0])
    assert (tape.address, tape.args) == ("/-stat/tape", [0, "", 0, 0 if stick else -1000])
