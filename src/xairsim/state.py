"""Console state: one value per catalog parameter, plus snapshots."""
from __future__ import annotations

import math
import struct

from . import factory, snapscope
from .catalog import Catalog, Param
from .codec import snap_to_grid
from .fx import PAR, TYPE, FxTypes, fill_fx

# Believable defaults where the generic rule (lowest value / 0.5 / unity fader) is wrong. Only used for parameters the
# catalog has no factory default for; the factory rules (data/factory.yaml) take care of the rest.
DEFAULT_BY_SUFFIX = {"/mix/on": 1, "/mix/lr": 1}
SCOPE_ALL = snapscope.SCOPE_ALL                # per-item flags of a snapshot (59 items on fw 1.26, see snapscope.py)


def same(a, b) -> bool:
    return a == b or (isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b))


def f32(x: float) -> float:
    """Round to float32 so stored values equal what goes over the wire."""
    return struct.unpack(">f", struct.pack(">f", x))[0]


def default_value(p: Param):
    if p.default is not None:
        return p.default
    if p.type == "s":
        return ""
    if p.type == "f":
        return 0.75 if p.codec and p.codec.kind == "fader" else 0.5
    if p.type == "x":
        return 0.0
    for suffix, v in DEFAULT_BY_SUFFIX.items():
        if p.path.endswith(suffix):
            return v
    lim = p.int_limits()
    return lim[0] if lim else 0


class State:
    def __init__(self, catalog: Catalog, name: str | None = None):
        self.catalog = catalog
        self.name = name or f"{catalog.model.id}-sim"
        self.snapshots: dict[int, dict] = {}
        self.fx = FxTypes(catalog.fx_types)
        self.rules = factory.load_rules()
        self.values: dict = {}
        self.reset()

    def reset(self) -> None:
        """Factory state (data/factory.yaml). Device settings, snapshots and global status survive a reset."""
        base = {p.path: default_value(p) for p in self.catalog.params.values()}
        for n in range(1, 65):                   # empty snapshot slot: no name, everything recalled
            base.setdefault(f"/-snap/{n:02d}/scope", SCOPE_ALL)
            if not base[f"/-snap/{n:02d}/scope"]:
                base[f"/-snap/{n:02d}/scope"] = SCOPE_ALL
        self.values = factory.compute(base, self.rules, self.fx, old=self.values or None)
        self.opaque: dict[str, object] = {}      # node arguments without a leaf address
        self.values.setdefault("/-prefs/name", self.name)
        self.values["/-prefs/name"] = self.name

    def fx_tags(self, slot: int) -> str:
        """OSC tags of /fx/<slot>/par/01..64 for the slot's current effect type ('-' = unused slot)."""
        return self.fx.tags(self.values[f"/fx/{slot}/type"])

    def get(self, path: str):
        return self.values[path]

    def set(self, path: str, raw):
        """Store a client-supplied value. Returns the stored value, or None if rejected."""
        m = PAR.fullmatch(path)
        value = self._coerce_fx_par(m, raw) if m else self.catalog.params[path].coerce(raw)
        if value is None:
            return None
        if isinstance(value, float):
            value = f32(value)
        self.values[path] = value
        if path == "/-prefs/name":
            self.name = value
        return value

    def _coerce_fx_par(self, m, raw):
        """FX parameter: its OSC type and whether it exists depend on the slot's current effect type."""
        slot, i = int(m.group(1)), int(m.group(2)) - 1
        tag = self.fx_tags(slot)[i]
        if tag == "-" or isinstance(raw, (str, bytes)) or raw is None:
            return None
        if tag != "f":
            return max(0, int(round(raw)))
        steps = self.fx.steps(self.values[f"/fx/{slot}/type"], i)      # grid of the selected effect type
        return snap_to_grid(raw, steps) if steps else min(1.0, max(0.0, float(raw)))

    def after_set(self, path: str) -> list[str]:
        """Changes the console makes to its own state after `path` was written; returns the changed paths.
        Selecting an effect type loads that type's default parameters (not verified on a real console)."""
        m = TYPE.fullmatch(path)
        return fill_fx(self.values, int(m.group(1)), self.values[path], self.fx) if m else []

    # ---- snapshots: whole-state copy at save time; a recall applies only what the scope includes (snapscope.py)
    def snap_scope(self, n: int) -> str:
        """The scope of the next save/load of slot n (/-snap/NN/scope)."""
        return snapscope.normalize(self.values[f"/-snap/{n:02d}/scope"])

    def snap_save(self, n: int) -> str:
        """Store the current state in slot n; returns the /-snapstore code of the scope that was saved."""
        name, scope = self.values["/-snap/name"], self.snap_scope(n)
        self.snapshots[n] = {"values": dict(self.values), "name": name, "scope": scope}
        self.values[f"/-snap/{n:02d}/name"] = name
        self.values["/-snap/index"] = n
        code = self.values[f"/-snapstore/{n:02d}/scope"] = snapscope.encode(scope)
        return code

    def snap_load(self, n: int) -> list[str]:
        """Recall snapshot n; returns the paths whose value changed (empty if the slot has no content).
        Only leaves covered by the scope of the load AND the scope the snapshot was saved with are applied."""
        snap = self.snapshots.get(n)
        if snap is None:
            return []
        scope = "".join("+" if a == b == "+" else "-" for a, b in zip(self.snap_scope(n), snap.get("scope", SCOPE_ALL)))
        changed = []
        for path, v in snap["values"].items():
            if snapscope.covers(scope, path) and not same(self.values[path], v):
                self.values[path] = v
                changed.append(path)
        self.values["/-snap/index"] = n
        self.values["/-snap/name"] = snap["name"]
        return changed

    def snap_delete(self, n: int) -> str:
        """Empty slot n; returns the /-snapstore code the console pushes (an untouched slot: everything included)."""
        self.snapshots.pop(n, None)
        self.values[f"/-snap/{n:02d}/name"] = ""
        self.values[f"/-snap/{n:02d}/scope"] = SCOPE_ALL
        code = self.values[f"/-snapstore/{n:02d}/scope"] = snapscope.encode(SCOPE_ALL)
        return code
