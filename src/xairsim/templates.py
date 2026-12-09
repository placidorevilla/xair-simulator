"""Path templates shared by the catalog build and the node table.

`{01..16}` zero-padded range, `{a,b,07..09}` list (items may be ranges), several tokens combine as a
cartesian product: "/ch/{01..02}/mix/{01,03}" -> 4 paths.
"""
from __future__ import annotations

import itertools
import re

TOKEN = re.compile(r"\{([^{}]+)\}")


def _values(tok: str) -> list[str]:
    out: list[str] = []
    for item in tok.split(","):
        m = re.fullmatch(r"(\d+)\.\.(\d+)", item)
        if m:
            lo, hi = m.groups()
            width = len(lo) if lo.startswith("0") and len(lo) > 1 else 0
            out += [str(n).zfill(width) for n in range(int(lo), int(hi) + 1)]
        else:
            out.append(item)
    return out


def expand(template: str) -> list[str]:
    parts = TOKEN.split(template)
    choices = [[p] if i % 2 == 0 else _values(p) for i, p in enumerate(parts)]
    return ["".join(c) for c in itertools.product(*choices)]
