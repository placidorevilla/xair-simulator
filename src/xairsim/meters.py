"""Meter blobs: layout from data/meters.yaml, idle values, overrides (`Meters.set`).

A blob is an int32 little-endian count followed by `count` int16 little-endian values (1/256 dB; the automixer gain slots too).
Meter 0 shows one strip chosen by the channel id of the subscription; its frame is derived from the
meters 1 and 6 so that values set there show up in it too.
"""
from __future__ import annotations

from pathlib import Path

import random
import re
import struct

import yaml

from . import _data

SILENCE = -32768                      # -128 dB
IDLE = {"level": SILENCE, "gr": 0, "gain": 0}
# Range of the `gr` and `gain` slots in dB: 0 down to `min` (the `min` of a run in meters.yaml; these are the defaults).
# Gate gain reduction is 0..-60 dB, compressor gain reduction 0..-18 dB, automixer gain 0..-12 dB.
DEFAULT_MIN = {"gr": -18.0, "gain": -12.0}
# Random idle levels (`Meters.randomize`): level slots between the two limits given, the other slots anywhere in their
# own range. All rounded to 0.1 dB so that they can be told apart in a printout.
DEFAULT_RANGE = (-90.0, -20.0)

# Strip id of meter 0 -> (meter 1 slots of its pre-fader l/r, meter 6 slot of its gate, of its compressor).
# Ids 0-15 are confirmed on hardware; the other ids follow a community description of the same order
# (aux, FX returns, buses, FX sends, main) and are ASSUMED.
STRIPS: dict[int, tuple[tuple[int, int], int | None, int | None]] = {}
for _ch in range(16):
    STRIPS[_ch] = ((_ch, _ch), _ch, 16 + _ch)
STRIPS[16] = ((16, 17), None, None)                                          # aux input
for _i in range(4):
    STRIPS[17 + _i] = ((18 + 2 * _i, 19 + 2 * _i), None, None)                 # FX returns 1-4
for _i in range(6):
    STRIPS[21 + _i] = ((26 + _i, 26 + _i), None, 32 + _i)                      # buses 1-6
for _i in range(4):
    STRIPS[27 + _i] = ((32 + _i, 32 + _i), None, None)                         # FX sends 1-4
STRIPS[31] = ((36, 37), None, 38)                                            # main


def slot_labels(layout: dict) -> dict[int, str]:
    """Label of every slot of one meter id: `{a..b}` becomes the numbers, `l, r` the two sides, other runs get `#k`."""
    out: dict[int, str] = {}
    for run in layout["slots"]:
        label, n = run["label"], run["n"]
        rng = re.search(r"\{(\d+)\.\.(\d+)\}", label)
        nums = list(range(int(rng.group(1)), int(rng.group(2)) + 1)) if rng else [None]
        width = len(rng.group(1)) if rng else 0
        sides = ["l", "r"] if "l, r" in label else [None]
        names = []
        for num in nums:
            for side in sides:
                t = label
                if num is not None:
                    t = t.replace(rng.group(0), str(num).zfill(width))
                if side:
                    t = t.replace("l, r", side)
                names.append(t)
        if len(names) != n:
            names = [f"{label} #{k + 1}" for k in range(n)] if n > 1 else [label]
        out.update({run["at"] + k: names[k] for k in range(n)})
    return out


def to_units(db: float) -> int:
    """dB -> slot units (1/256 dB), clamped to the int16 range."""
    return max(-32768, min(32767, round(db * 256)))


def to_db(units: int) -> float:
    """Slot units -> dB."""
    return units / 256


class Meters:
    """Holds the idle frame of every meter id; `set()` overrides single slots (1/256 dB units).

    Debugging aids: `randomize()` gives every slot its own random idle level (so that a meter showing the wrong
    slot is noticed at once), `jitter` adds up to +-`jitter` dB of random noise to every slot of every frame
    (slots idling at silence stay silent; gain reduction and automixer gain stay inside their range), `set_idle()` changes one slot.
    Slots overridden with `set()` are sent exactly as given.
    """

    def __init__(self, layout: dict[int, dict], seed: int | None = None):
        self.layout = {int(k): v for k, v in layout.items()}
        self.idle: dict[int, list[int]] = {}
        self.kinds: dict[int, list[str]] = {}
        self.lows: dict[int, list[float | None]] = {}     # lowest dB of a gr/gain slot (highest is 0), None for levels
        for mid, spec in self.layout.items():
            frame: list[int | None] = [None] * spec["count"]
            kinds: list[str | None] = [None] * spec["count"]
            lows: list[float | None] = [None] * spec["count"]
            for run in spec["slots"]:
                for i in range(run["at"], run["at"] + run["n"]):
                    if frame[i] is not None:
                        raise ValueError(f"meters/{mid}: slot {i} defined twice")
                    frame[i] = IDLE[run["kind"]]
                    kinds[i] = run["kind"]
                    lows[i] = float(run.get("min", DEFAULT_MIN.get(run["kind"]))) if run["kind"] != "level" else None
            if None in frame:
                raise ValueError(f"meters/{mid}: slot {frame.index(None)} not defined")
            self.idle[mid] = frame
            self.kinds[mid] = kinds
            self.lows[mid] = lows
        self.override: dict[int, dict[int, int]] = {}
        self.jitter = 0.0                                # dB, maximum deviation per slot and frame
        self.rng = random.Random(seed)
        self.labels = {mid: slot_labels(spec) for mid, spec in self.layout.items()}

    @classmethod
    def load(cls, path: Path | str | None = None, seed: int | None = None) -> "Meters":
        return cls(yaml.safe_load(_data.read_text(_data.METERS, path)), seed)

    # ---- idle levels
    def randomize(self, lo: float = DEFAULT_RANGE[0], hi: float = DEFAULT_RANGE[1], seed: int | None = None) -> None:
        """Give every slot a random idle level: level slots in [lo, hi] dB, gain reduction and automixer gain anywhere in
        their own range (0 down to the slot's minimum). Meter 0 has no idle levels of its own for slots 0-3 (they follow the strip, see `frame`)."""
        if lo > hi:
            lo, hi = hi, lo
        if seed is not None:
            self.rng = random.Random(seed)
        for mid, frame in self.idle.items():
            for slot, kind in enumerate(self.kinds[mid]):
                low = self.lows[mid][slot]
                db = self.rng.uniform(lo, hi) if kind == "level" else self.rng.uniform(low, 0)
                frame[slot] = to_units(round(db, 1))

    def set_idle(self, mid: int, slot: int, db: float) -> None:
        """Idle level of one slot in dB; gain reduction and automixer gain are kept inside their range (0 down to the minimum)."""
        low = self.lows[mid][slot]
        if low is not None:
            db = max(low, min(0.0, db))
        self.idle[mid][slot] = to_units(db)

    def idle_db(self, mid: int, slot: int) -> float:
        return to_db(self.idle[mid][slot])

    def table(self, mids: list[int] | None = None) -> list[tuple[int, int, str, float]]:
        """(meter id, slot, label, idle level in dB) of every slot; level slots at silence read -128.0."""
        return [(mid, slot, self.labels[mid][slot], self.idle_db(mid, slot))
                for mid in (mids if mids is not None else sorted(self.idle)) for slot in range(len(self.idle[mid]))]

    def format_table(self, mids: list[int] | None = None) -> str:
        """Printable list of all meter names and their idle level."""
        lines = []
        for mid in (mids if mids is not None else sorted(self.idle)):
            note = "  (slots 0-3 follow the strip id of the subscription)" if mid == 0 else ""
            lines.append(f"meter {mid}: {self.layout[mid]['desc']}{note}")
            for _, slot, label, db in self.table([mid]):
                if mid == 0 and slot < 4:
                    continue
                lines.append(f"  /meters/{mid}[{slot:3d}] {label:<48} {db:8.1f} dB")
        return "\n".join(lines)

    def find(self, text: str) -> list[tuple[int, int]]:
        """(meter id, slot) of every slot whose label contains `text` (case-insensitive)."""
        text = text.lower()
        return [(mid, slot) for mid in sorted(self.labels) for slot, name in sorted(self.labels[mid].items())
                if text in name.lower()]

    def known(self, mid: int) -> bool:
        return mid in self.idle

    def set(self, mid: int, slot: int, value: int) -> None:
        self.override.setdefault(mid, {})[slot] = max(-32768, min(32767, int(value)))

    def frame(self, mid: int, strip: int | None = None) -> list[int]:
        """Values of meter `mid`; for meter 0, those of strip id `strip` (default 0)."""
        out = list(self.idle[mid])
        if self.jitter > 0:
            for slot, kind in enumerate(self.kinds[mid]):
                if out[slot] == SILENCE and kind == "level":
                    continue                              # silence stays silent
                out[slot] += round(self.rng.uniform(-self.jitter, self.jitter) * 256)
                low = self.lows[mid][slot]
                out[slot] = max(-32768, min(32767, out[slot])) if low is None else max(round(low * 256), min(0, out[slot]))
        for slot, v in self.override.get(mid, {}).items():
            out[slot] = v
        if mid == 0 and strip in STRIPS:
            (l, r), gate, comp = STRIPS[strip]
            pre = self.frame(1)
            out[0], out[1] = pre[l], pre[r]
            dyn = self.frame(6)
            out[2] = dyn[gate] if gate is not None else out[2]
            out[3] = dyn[comp] if comp is not None else out[3]
        return out

    def blob(self, mid: int, strip: int | None = None) -> bytes:
        frame = self.frame(mid, strip)
        return struct.pack(f"<i{len(frame)}h", len(frame), *frame)
