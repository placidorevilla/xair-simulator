import struct

import pytest

from xairsim.meters import IDLE, Meters, slot_labels

from test_server import Client, server  # noqa: F401  (fixture)

# Value counts from the protocol description (id -> slots)
SIZES = {0: 8, 1: 40, 2: 36, 3: 56, 4: 100, 5: 44, 6: 39, 7: 16, 8: 4, 9: 4}


def values(m):
    n = struct.unpack("<i", m.args[0][:4])[0]
    return struct.unpack(f"<{n}h", m.args[0][4:])


def test_layout_sizes_and_idle():
    meters = Meters.load()
    assert {mid: len(f) for mid, f in meters.idle.items()} == SIZES
    assert all(len(meters.blob(mid)) == 4 + 2 * n for mid, n in SIZES.items())
    assert set(meters.idle[6]) == {0}                    # every gain-reduction slot idles at 0 dB
    assert set(meters.idle[7]) == {0}                    # automix gains: unity
    assert set(meters.idle[1]) == {IDLE["level"]}
    assert meters.idle[0] == [-32768, -32768, 0, 0, -32768, -32768, -32768, -32768]
    assert meters.idle[3][2:12] == [0] * 10 and meters.idle[3][12:14] == [-32768] * 2


def test_meter0_follows_strip():
    meters = Meters.load()
    meters.set(1, 7, -5000)                              # channel 8 pre-fader
    meters.set(6, 7, -2560)                              # channel 8 gate gain reduction
    meters.set(6, 16 + 7, -512)                          # channel 8 compressor gain reduction
    assert meters.frame(0, 7)[:4] == [-5000, -5000, -2560, -512]
    assert meters.frame(0, 0)[:4] == [-32768, -32768, 0, 0]
    assert meters.frame(0, 99) == meters.idle[0]         # unknown strip id: idle frame


def test_subscribe_meter0_with_strip(server):
    port, state = server
    state.proto.meters.set(1, 7, -4096)
    c = Client(port)
    c.send("/batchsubscribe", "meters/0", "/meters/0", 7, 7, 1)
    c.sock.settimeout(1.0)
    m = c.recv()
    assert m.address == "meters/0" and values(m)[:2] == (-4096, -4096)
    c.send("/unsubscribe", "meters/0")


def test_plain_meters_command(server):
    port, _ = server
    c = Client(port)
    c.send("/meters", "/meters/8")
    c.sock.settimeout(1.0)
    m = c.recv()
    assert m.address == "/meters/8" and values(m) == (-32768,) * 4
    c.send("/unsubscribe", "/meters/8")


def test_slot_labels_cover_every_slot():
    meters = Meters.load()
    for mid, n in SIZES.items():
        names = slot_labels(meters.layout[mid])
        assert sorted(names) == list(range(n)) and len(set(names.values())) == n    # unique label per slot
    assert slot_labels(meters.layout[1])[0] == "channel 01 pre" and slot_labels(meters.layout[1])[19] == "FX return 1 pre r"
    assert slot_labels(meters.layout[0])[5] == "post-fader r" and slot_labels(meters.layout[6])[23] == "channel 08 compressor gain reduction"


# ---- debugging aids: random idle levels, jitter, /-sim/meter control

def test_randomize_is_repeatable_and_within_limits():
    a, b = Meters.load(seed=7), Meters.load(seed=7)
    a.randomize(-60, -30)
    b.randomize(-60, -30)
    assert a.idle == b.idle
    for mid in a.idle:
        for slot, kind in enumerate(a.kinds[mid]):
            db = a.idle_db(mid, slot)
            if kind == "level":
                assert -60.05 <= db <= -29.95
            else:                                                     # gr and automix gain: 0 down to the minimum of the slot
                assert a.lows[mid][slot] - 0.05 <= db <= 0
    assert Meters.load(seed=8).idle == Meters.load(seed=8).idle      # untouched meters stay at the idle defaults
    assert a.blob(1)[4:6] == struct.pack("<h", a.idle[1][0])          # the stream carries the idle level


def test_jitter_is_bounded_and_keeps_silence_and_gr_sign():
    meters = Meters.load(seed=3)
    meters.randomize(-60, -30)
    meters.jitter = 1.0
    seen = set()
    for _ in range(50):
        f = meters.frame(1)
        seen.update(f)
        assert all(abs(v - i) <= 256 for v, i in zip(f, meters.idle[1]))
        assert all(v <= 0 for v in meters.frame(6))                   # gain reduction never positive
    assert len(seen) > 40                                             # it really moves
    quiet = Meters.load()
    quiet.jitter = 1.0
    assert quiet.frame(1) == quiet.idle[1]                            # silence stays silent
    assert all(v <= 0 for v in quiet.frame(6))
    meters.set(1, 0, -1234)
    assert meters.frame(1)[0] == -1234                                # overrides are exact


def test_set_idle_and_find_and_table():
    meters = Meters.load()
    meters.set_idle(1, 2, -42.5)
    assert meters.idle[1][2] == round(-42.5 * 256) and meters.idle_db(1, 2) == -42.5
    meters.set_idle(7, 0, -6)                                         # automix gain: plain dB, 1/256 dB units like the rest
    assert meters.idle[7][0] == -1536 and meters.idle_db(7, 0) == -6.0
    assert meters.find("CHANNEL 03 pre") == [(1, 2)]
    table = meters.format_table([1, 9])
    assert "channel 03 pre" in table and "-42.5 dB" in table and "record l" in table
    assert len(meters.table()) == sum(SIZES.values())


def test_sim_meter_osc_control(server):
    port, state = server
    meters = state.proto.meters
    c = Client(port)
    assert c.ask("/-sim/meter/jitter", 0.5).args == [0.5] and meters.jitter == 0.5
    assert c.ask("/-sim/meter/jitter").args == [0.5]                  # query
    assert c.ask("/-sim/meter/jitter", -3.0).args == [0.0]            # negative -> off
    assert c.ask("/-sim/meter/idle/1/4", -30.0).args == [-30.0] and meters.idle_db(1, 4) == -30.0
    assert c.ask("/-sim/meter/idle/1/4").args == [-30.0]
    assert c.ask("/-sim/meter/idle/8", -10.0) and set(meters.idle[8]) == {round(-10 * 256)}
    assert c.ask("/-sim/meter/idle", "channel 03 pre", -20.0).args == [-20.0] and meters.idle_db(1, 2) == -20.0
    assert c.ask("/-sim/meter/idle", -50.0) and all(meters.idle_db(1, k) == -50.0 for k in range(40))
    assert c.ask("/-sim/meter/randomize", -40.0, -30.0, 5) is not None
    assert all(-40.05 <= meters.idle_db(1, k) <= -29.95 for k in range(40))
    assert c.ask("/-sim/meter/list") is not None
    assert c.ask("/-sim/meter/idle/99", -1.0) is None and c.ask("/-sim/meter/idle/1/99", -1.0) is None
    assert c.ask("/-sim/meter/idle/8", -10.0)                         # (the randomize above changed it)
    c.send("/batchsubscribe", "meters/8", "/meters/8", 0, 0, 1)       # the stream carries the new idle level
    c.sock.settimeout(1.0)
    assert values(c.recv()) == (round(-10 * 256),) * 4
    c.send("/unsubscribe", "meters/8")


def test_gain_reduction_and_automix_ranges():
    meters = Meters.load(seed=5)
    assert meters.lows[6][0] == -60 and meters.lows[6][16] == -18 and meters.lows[0][2] == -60 and meters.lows[0][3] == -18
    assert meters.lows[7] == [-12.0] * 16
    for mid, slot, db in ((6, 0, -100), (6, 16, -100), (7, 4, -100), (7, 4, 5)):
        meters.set_idle(mid, slot, db)                                # clamped to the range of the slot
    assert (meters.idle_db(6, 0), meters.idle_db(6, 16), meters.idle_db(7, 4)) == (-60, -18, 0)
    meters.randomize(-60, -30, seed=1)
    meters.jitter = 3.0
    for _ in range(100):
        g6, g7 = meters.frame(6), meters.frame(7)
        assert all(-60 * 256 <= v <= 0 for v in g6[:16]) and all(-18 * 256 <= v <= 0 for v in g6[16:39])
        assert all(-12 * 256 <= v <= 0 for v in g7)
    assert all(-12 <= meters.idle_db(7, k) <= 0 for k in range(16)) and all(-18 <= meters.idle_db(6, k) <= 0 for k in range(16, 32))
