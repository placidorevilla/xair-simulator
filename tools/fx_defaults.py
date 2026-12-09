#!/usr/bin/env python3
"""Read the factory parameters of every effect type from a console (a real XR18 or the simulator).

Selecting an effect type loads that type's default parameters. `run` selects every type in one effect slot, reads
`/fx/N/par/01..64` and writes the result; `check` compares such a file with the catalog (`fx_types[].tags/defaults`).

  fx_defaults.py run   --host H [--slot 1] [--types 0-60] [--out fx-defaults.yaml] --i-saved-a-snapshot
  fx_defaults.py check fx-defaults.yaml            report every type whose tags or defaults differ from the catalog

`run` WRITES to the mixer: it changes the effect type of the slot 61 times and puts the original type and parameters back at
the end (also on Ctrl+C). Mute or disconnect what must not hear the effect, and keep a snapshot of your own state.
Values are compared with a tolerance of 1e-6 (the console stores 32 bit floats).
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from scope_probe import Mixer  # noqa: E402
from xairsim.catalog import Catalog  # noqa: E402

SLOTS = 64
TOL = 1e-6


def read_pars(mx: Mixer, slot: int) -> list:
    """The 64 parameter slots of an effect slot (NaN for unused ones, None for no answer)."""
    mx.remote()
    paths = [f"/fx/{slot}/par/{i:02d}" for i in range(1, SLOTS + 1)]
    for path in paths:
        mx.send(path)
    got = {m.address: m.args[0] for m in mx.drain(mx.quiet) if m.args}
    return [got.get(p) for p in paths]


def parse_types(text: str, catalog: Catalog) -> list[int]:
    if not text:
        return [t["id"] for t in catalog.fx_types]
    out = []
    for part in text.split(","):
        lo, _, hi = part.partition("-")
        out += range(int(lo), int(hi or lo) + 1)
    return out


def tags_of(values: list) -> str:
    """'f' / 'i' per used slot (the leading run of non-NaN values); an int leaf comes back as an int."""
    out = ""
    for v in values:
        if v is None or (isinstance(v, float) and math.isnan(v)):
            break
        out += "i" if isinstance(v, int) and not isinstance(v, bool) else "f"
    return out


def run(mx: Mixer, slot: int, types: list[int], log=print) -> dict:
    old_type = mx.get(f"/fx/{slot}/type")
    old_pars = read_pars(mx, slot)
    if old_type is None:
        raise SystemExit("no answer from the mixer")
    result = {"slot": slot, "types": {}}
    try:
        for t in types:
            mx.send(f"/fx/{slot}/type", t)
            mx.drain(0.3)
            values = read_pars(mx, slot)
            tags = tags_of(values)
            result["types"][t] = {"tags": tags, "values": [round(v, 7) if isinstance(v, float) else v for v in values[:len(tags)]]}
            log(f"type {t:2}: {len(tags):2} parameters")
    finally:                                                # put the slot back as it was
        mx.send(f"/fx/{slot}/type", old_type)
        mx.drain(0.3)
        for i, v in enumerate(old_pars, 1):
            if v is not None and not (isinstance(v, float) and math.isnan(v)):
                mx.send(f"/fx/{slot}/par/{i:02d}", v)
        mx.drain(mx.quiet)
    return result


def check(result: dict, catalog: Catalog) -> list[str]:
    by_id = {t["id"]: t for t in catalog.fx_types}
    out = []
    for t, got in sorted(result["types"].items()):
        want = by_id.get(t)
        if want is None:
            out.append(f"type {t}: not in the catalog")
        elif got["tags"] != want["tags"]:
            out.append(f"type {t} {want['code']}: tags {got['tags']} (catalog {want['tags']})")
        else:
            bad = [(i + 1, w, g) for i, (w, g) in enumerate(zip(want["defaults"], got["values"])) if abs(w - g) > TOL]
            if bad:
                out.append(f"type {t} {want['code']}: {len(bad)} default(s) differ (par, catalog, console): "
                           + ", ".join(f"{i} {w:g} {g:g}" for i, w, g in bad[:6]))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--host", required=True)
    r.add_argument("--port", type=int, default=10024)
    r.add_argument("--slot", type=int, default=1, choices=[1, 2, 3, 4])
    r.add_argument("--types", default="", help="e.g. 0-60 or 7,26 (default: all types of the catalog)")
    r.add_argument("--out", default="fx-defaults.yaml")
    r.add_argument("--i-saved-a-snapshot", action="store_true", required=True)
    sub.add_parser("check").add_argument("file")
    a = ap.parse_args()
    cat = Catalog.load()
    if a.cmd == "run":
        res = run(Mixer(a.host, a.port, quiet=0.5), a.slot, parse_types(a.types, cat))
        Path(a.out).write_text(yaml.safe_dump(res, sort_keys=False))
        print(f"written {a.out}; now: fx_defaults.py check {a.out}")
    else:
        problems = check(yaml.safe_load(Path(a.file).read_text()), cat)
        print("\n".join(problems) or "all effect types match the catalog")
        sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
