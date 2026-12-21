"""Load the generated catalog and expose it as Param objects keyed by OSC path."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from . import _data
from .codec import Codec, snap_to_grid
from . import models

_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


@dataclass(frozen=True)
class Param:
    path: str
    type: str                 # i f s x (x = untyped)
    access: str               # rw ro wo
    codec: Codec | None
    enum: tuple[str, ...] | None
    range: tuple[int, int] | None
    bitmask: int | None
    units: str
    desc: str
    verify: bool
    status: str = ""          # 'unused' = the address answers but the console has no function behind it
    default: object = None   # factory value, when known
    steps: int | None = None  # floats only: the console keeps the value on a grid of this many steps
    maxlen: int | None = None  # strings only: the console keeps at most this many characters (longer values are truncated)

    def int_limits(self) -> tuple[int, int] | None:
        if self.enum:
            return 0, len(self.enum) - 1
        if self.bitmask:
            return 0, (1 << self.bitmask) - 1
        return self.range

    def coerce(self, value):
        """Convert an incoming OSC argument to the stored value; None if unusable."""
        if self.type == "x":
            return value
        if self.type == "s":
            if not isinstance(value, str):
                return None
            return value[:self.maxlen] if self.maxlen else value
        if isinstance(value, (str, bytes)) or value is None:
            return None
        if self.type == "f":
            return snap_to_grid(value, self.steps) if self.steps else min(1.0, max(0.0, float(value)))
        lo, hi = self.int_limits() or (-(2**31), 2**31 - 1)
        return min(hi, max(lo, int(round(value))))


class Catalog:
    def __init__(self, data: dict, model: str | None = None):
        """`data` is the XR18 reference catalog; the catalog of `model` (default XR18) is derived from it (models.py)."""
        self.model = models.get(model)
        self._reference = data
        data = models.derive(data, self.model)
        self.meta = data["meta"]
        self.enums = {k: tuple(v) for k, v in data["enums"].items()}
        self.scales = data["scales"]
        self.candidates = data["candidates"]
        self.fx_types = data.get("fx_types", [])      # FX engine types (catalog/src/fx.yaml in the repository)
        self.params = {p["path"]: self._param(p) for p in data["params"]}

    def _param(self, p: dict) -> Param:
        return Param(
            path=p["path"], type=p["type"], access=p["access"],
            codec=Codec.from_scale(p["scale"]) if "scale" in p else None,
            enum=self.enums[p["enum"]] if "enum" in p else None,
            range=tuple(p["range"]) if "range" in p else None,
            bitmask=p.get("bitmask"), units=p.get("units", ""),
            desc=p["desc"], verify=p.get("verify", False), default=p.get("default"),
            status=p.get("status", ""), steps=p.get("steps"), maxlen=p.get("maxlen"))

    @classmethod
    def load(cls, path: Path | str | None = None, model: str | None = None) -> "Catalog":
        """The catalog shipped with the package, or the YAML file at `path`, for `model` (default XR18)."""
        return cls(yaml.load(_data.read_text(_data.CATALOG, path), Loader=_Loader), model)

    def export(self) -> dict:
        """The catalog of this model as a plain dict (what `xairsim --export-catalog` writes)."""
        return models.derive(self._reference, self.model)
