"""The USB stick recorder/player of the XR16, XR12 and MR12 (docs/PROTOCOL.md section 8)."""
import pytest

from xairsim import osc, persistence
from xairsim.catalog import Catalog
from xairsim.server import XairServer
from xairsim.state import State

CLIENT, OTHER = ("127.0.0.1", 40000), ("127.0.0.1", 40001)
STOP, PPAUSE, PLAY, RPAUSE, REC, FF, REW = range(7)


class Rig:
    def __init__(self, model="XR16"):
        self.now, self.sent = 0.0, []
        self.state = State(Catalog.load(model=model))
        self.srv = XairServer(self.state, clock=lambda: self.now)
        self.srv.transport = self
        self.send("/xremotenfb")

    def sendto(self, data, addr):
        m = osc.decode(data)[0]
        self.sent.append((addr, m.address, m.args))

    def send(self, path, *args, addr=CLIENT):
        self.sent = []
        self.srv.datagram_received(osc.encode(path, *args), addr)
        return [(a, v[0] if len(v) == 1 else v) for to, a, v in self.sent if to == CLIENT]

    def wait(self, seconds):
        """Let time pass as a running simulator does (it ticks all along); `sent` collects the pushes."""
        self.sent = []
        while seconds > 0:
            step = min(seconds, 1.0)
            seconds -= step
            self.now += step
            self.srv.tick_stick()
            self.srv.datagram_received(osc.encode("/xremotenfb"), CLIENT)

    def tape(self):
        return self.send("/-stat/tape")[0][1]          # state, file, etime, rtime

    def listing(self):
        count = self.state.get("/-stat/usb/count")
        return [tuple(self.send(f"/-stat/usb/{i:03d}")[0][1][::-1]) for i in range(1, count + 1)]


@pytest.mark.parametrize("model", ["XR16", "XR12", "MR12"])
def test_boot(model):
    r = Rig(model)
    assert r.tape() == [STOP, "", 0, 0]
    assert r.send("/-stat/usb")[0][1] == ["", 5]
    assert r.send("/-stat/usbmounted") == [("/-stat/usbmounted", 1)]
    assert r.listing() == [("Recordings", 1), ("Walk-in music", 1), ("Click 120 BPM.wav", 0), ("Intro.wav", 0), ("Outro.wav", 0)]


def test_no_stick_without_a_host_port():
    r = Rig("XR18")
    assert r.tape() == [STOP, "", 0, -1000]
    assert r.send("/-stat/usb/001") == []
    assert r.send("/-stat/tape/state", PLAY) == []
    r.wait(5)
    assert r.tape() == [PLAY, "", 0, -1000]


def test_folder_change_pushes_entries_then_count_and_no_echo():
    r = Rig()
    pushed = r.send("/-stat/usb/path", "/Walk-in music")
    assert pushed == [("/-stat/usb/001/name", "Bossa.wav"), ("/-stat/usb/001/type", 0),
                      ("/-stat/usb/002/name", "Lounge.wav"), ("/-stat/usb/002/type", 0),
                      ("/-stat/usb/003/name", "Soul.wav"), ("/-stat/usb/003/type", 0), ("/-stat/usb/count", 3)]
    assert r.send("/-stat/usb/path", "/Recordings") == [("/-stat/usb/count", 0)]


def test_play_wind_pause():
    r = Rig()
    assert r.send("/-stat/tape/file", "Click 120 BPM.wav") == [("/-stat/tape/rtime", 90)]
    assert r.send("/-stat/tape/state", PLAY) == []
    r.wait(3)
    assert r.tape() == [PLAY, "Click 120 BPM.wav", 3, 87]
    r.send("/-stat/tape/state", PPAUSE)
    r.wait(10)
    assert r.tape() == [PPAUSE, "Click 120 BPM.wav", 3, 87]
    r.send("/-stat/tape/state", FF)
    r.wait(2)
    assert r.tape() == [FF, "Click 120 BPM.wav", 23, 67]
    r.send("/-stat/tape/state", REW)
    r.wait(60)
    assert r.tape() == [REW, "Click 120 BPM.wav", 0, 90]
    r.send("/-stat/tape/state", PLAY)
    r.wait(5)
    assert r.send("/-stat/tape/state", STOP) == [("/-stat/tape/etime", 0), ("/-stat/tape/rtime", 90)]


@pytest.mark.parametrize("state", [PPAUSE, PLAY, FF, REW])
def test_missing_file_falls_back_to_stop(state):
    r = Rig()
    assert r.send("/-stat/tape/state", state) == [("/-stat/tape/state", STOP)]


def test_missing_file_chosen_while_playing_stops():
    r = Rig()
    r.send("/-stat/tape/file", "Intro.wav")
    r.send("/-stat/tape/state", PLAY)
    r.send("/-stat/tape/file", "nothing.wav")
    assert r.tape() == [STOP, "nothing.wav", 0, 0]


def test_end_of_file_with_play_folder():
    r = Rig()
    r.send("/-stat/tape/file", "Intro.wav")
    r.send("/-stat/tape/state", PLAY)
    r.wait(35)
    assert ("/-stat/tape/file", "Outro.wav") in [(a, v[0]) for _, a, v in r.sent]
    assert r.tape() == [PLAY, "Outro.wav", 0, 48]
    r.wait(48)                                     # the last file of the folder
    assert r.tape() == [STOP, "Outro.wav", 0, 48]


def test_end_of_file_keeps_winding_and_stops_without_play_folder():
    r = Rig()
    r.send("/-stat/tape/file", "/Walk-in music/Bossa.wav")
    r.send("/-stat/tape/state", FF)
    r.wait(22)
    assert r.tape() == [FF, "/Walk-in music/Lounge.wav", 0, 187]
    r.send("/-prefs/playnext", 0)
    r.wait(19)
    assert r.tape() == [STOP, "/Walk-in music/Lounge.wav", 0, 187]


def test_record_pause_and_save():
    r = Rig()
    r.send("/-stat/usb/path", "/Recordings")
    pushed = r.send("/-stat/tape/state", REC)
    assert pushed == [("/-stat/tape/file", "/Recordings/Take 01.wav"), ("/-stat/tape/rtime", -1)]
    r.wait(4)
    r.send("/-stat/tape/state", RPAUSE)
    r.wait(100)
    r.send("/-stat/tape/state", REC)
    r.wait(2)
    r.send("/-stat/tape/file", "/Recordings/Take 01.wav")        # X-Air Edit writes the name back when it connects
    assert r.tape() == [REC, "/Recordings/Take 01.wav", 6, -1]
    pushed = r.send("/-stat/tape/state", STOP)
    assert pushed == [("/-stat/usb/001/name", "Take 01.wav"), ("/-stat/usb/001/type", 0), ("/-stat/usb/count", 1),
                      ("/-stat/tape/etime", 0), ("/-stat/tape/rtime", 6)]
    r.send("/-stat/tape/state", REC)
    assert r.tape()[1] == "/Recordings/Take 02.wav"


@pytest.mark.parametrize("path,value", [("/-stat/tape/state", PLAY), ("/-stat/tape/file", "Intro.wav")])
def test_other_ways_out_of_a_recording_keep_the_take(path, value):
    r = Rig()
    r.send("/-stat/tape/state", REC)
    r.wait(7)
    r.send(path, value)
    assert r.tape()[0] == STOP and r.tape()[2] == 0
    assert ("Take 01.wav", 0) in r.listing()


def test_other_clients_get_the_write_and_the_consequences():
    r = Rig()
    r.send("/xremotenfb", addr=OTHER)
    r.send("/-stat/tape/state", REC)
    assert [a for to, a, _ in r.sent if to == OTHER] == ["/-stat/tape/state", "/-stat/tape/file", "/-stat/tape/rtime"]


def test_initall_puts_the_stick_back_to_the_start():
    r = Rig()
    r.send("/-stat/usb/path", "/Walk-in music")
    r.send("/-stat/tape/file", "/Walk-in music/Soul.wav")
    r.send("/-stat/tape/state", PLAY)
    r.wait(5)
    pushed = r.send("/-action/initall", 1)
    assert ("/-stat/usb/count", 5) in pushed and ("/-stat/usb/001/name", "Recordings") in pushed
    assert r.tape() == [STOP, "", 0, 0] and r.state.get("/-stat/usb/path") == ""


def test_a_saved_state_does_not_bring_the_tape_back(tmp_path):
    r = Rig()
    r.send("/-stat/tape/file", "Intro.wav")
    r.send("/-stat/tape/state", PLAY)
    persistence.save_file(r.state, tmp_path / "s.json")
    r.send("/-stat/tape/state", STOP)
    r.srv.state_file = str(tmp_path / "s.json")
    assert not [p for p in r.srv.reload_state() if p.startswith("/-stat/")]
    assert r.tape() == [STOP, "Intro.wav", 0, 35]


def test_model_catalog_of_recorder_and_line_gain():
    for model, first_line in (("XR16", 9), ("XR12", 5), ("MR12", 5)):
        p = Catalog.load(model=model).params
        for path in ("/routing/usb/01/src", "/routing/usb/02/pos", "/headamp/18/gain", "/headamp/24/gain"):
            assert p[path].status == "", (model, path)
        assert p["/headamp/17/gain"].desc == f"Line input {first_line} gain"
        assert p["/headamp/24/gain"].steps == 65
        assert p["/routing/usb/03/src"].status == "unused"
    assert Catalog.load().params["/headamp/18/gain"].status == "unused"


def test_edit_labels_of_fx_enums():
    fx = {t["code"]: t["params"] for t in Catalog.load().fx_types if t.get("params")}
    enum = lambda code, n: Catalog.load().enums[fx[code][n - 1]["enum"]]
    assert enum("ULC", 6)[-1] == enum("ULC2", 12)[-1] == "ALL"
    assert enum("CMB", 2) == ("OFF", "Bd1", "Bd2", "Bd3", "Bd4", "Bd5") == enum("CMB2", 31)
    assert enum("DES", 6) == ("ST", "MS") and enum("EDI", 2) == ("ST", "M/S")
    assert enum("DIMC", 2) == ("M", "ST")


def test_entry_node_is_type_then_name():
    """X-Air Edit decodes the reply by position: with the name first it lists nameless files."""
    r = Rig()
    assert r.send("/-stat/usb/001")[0][1] == [1, "Recordings"]
    assert r.send("/-stat/usb/003")[0][1] == [0, "Click 120 BPM.wav"]
