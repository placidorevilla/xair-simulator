"""FX engine types: which of the 64 /fx/N/par/NN slots a type uses, their OSC types and default values.

Source: catalog/src/fx.yaml of the repository (copied into the generated catalog as `fx_types`). An unused slot reads back as NaN.
"""
from __future__ import annotations

import math
import re

from .codec import snap_to_grid

SLOTS = 64
PAR = re.compile(r"/fx/([1-4])/par/(\d\d)")
TYPE = re.compile(r"/fx/([1-4])/type")
NAN = float("nan")


class FxTypes:
    def __init__(self, entries: list[dict]):
        self.by_id = {e["id"]: e for e in entries}

    def tags(self, type_id: int) -> str:
        """64 characters: 'f' / 'i' for a used slot, '-' for an unused one."""
        e = self.by_id.get(type_id)
        return (e["tags"] if e else "").ljust(SLOTS, "-")

    def steps(self, type_id: int, index: int) -> int | None:
        """Grid size of float parameter `index` (0-based, /fx/N/par/<index+1>) of the type, None if unknown or not a float."""
        params = self.by_id.get(type_id, {}).get("params") or []
        return params[index].get("steps") if index < len(params) else None

    def defaults(self, type_id: int) -> list:
        """Value of every slot right after selecting the type (NaN where unused)."""
        e, tags = self.by_id.get(type_id, {}), self.tags(type_id)
        known = e.get("defaults", [])
        out = []
        for i, t in enumerate(tags):
            if t == "-":
                out.append(NAN)
            elif i < len(known):
                out.append(known[i])
            else:
                out.append(0.5 if t == "f" else 0)
        return out


def same(a, b) -> bool:
    return a == b or (isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b))


def fill_fx(values: dict, slot: int, type_id: int, fx: FxTypes) -> list[str]:
    """Load the default parameters of `type_id` into /fx/<slot>/par/NN; returns the paths whose value changed."""
    changed = []
    for i, v in enumerate(fx.defaults(type_id)):
        path = f"/fx/{slot}/par/{i + 1:02d}"
        if path in values and not same(values[path], v):
            changed.append(path)
        values[path] = v
    return changed
