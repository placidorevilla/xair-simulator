"""Float (0..1, as sent on the wire) <-> engineering value conversion."""
from __future__ import annotations

import math
from dataclasses import dataclass

# Fader law: (from, to, slope, offset): dB = slope * f + offset.  Same as the X32 law (not yet confirmed on an XR18).
FADER_SEGMENTS = ((0.0, 0.0625, 480, -90), (0.0625, 0.25, 160, -70),
                  (0.25, 0.5, 80, -50), (0.5, 1.0, 40, -30))


def snap_to_grid(v: float, steps: int) -> float:
    """Clamp `v` to 0..1 and round it to the nearest of the `steps` grid points k / (steps - 1)."""
    v = min(1.0, max(0.0, float(v)))
    return math.floor(v * (steps - 1) + 0.5) / (steps - 1)


@dataclass(frozen=True)
class Codec:
    kind: str                 # lin | log | fader
    lo: float                 # engineering value at 0.0 (unused for fader)
    hi: float                 # engineering value at 1.0

    @classmethod
    def from_scale(cls, s: dict) -> "Codec":
        if s["kind"] == "fader":
            return cls("fader", float("-inf"), 10.0)
        return cls(s["kind"], float(s["min"]), float(s["max"]))

    def to_eng(self, f: float) -> float:
        f = min(1.0, max(0.0, f))
        if self.kind == "lin":
            return self.lo + f * (self.hi - self.lo)
        if self.kind == "log":
            return self.lo * (self.hi / self.lo) ** f
        if f <= 0.0:
            return float("-inf")
        for a, b, slope, off in FADER_SEGMENTS:
            if f < b or b == 1.0:
                return slope * f + off
        raise AssertionError  # pragma: no cover

    def to_float(self, eng: float) -> float:
        if self.kind == "lin":
            f = (eng - self.lo) / (self.hi - self.lo)
        elif self.kind == "log":
            f = math.log(eng / self.lo) / math.log(self.hi / self.lo)
        else:
            if eng == float("-inf") or eng <= -90:
                return 0.0
            for a, b, slope, off in FADER_SEGMENTS:
                f = (eng - off) / slope
                if a <= f <= b:
                    return f
            f = 1.0 if eng > 0 else 0.0
        return min(1.0, max(0.0, f))
