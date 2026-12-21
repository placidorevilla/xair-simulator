#!/usr/bin/env python3
"""Expand the templated YAML sources in catalog/src into src/xairsim/data/xr18-catalog.yaml.

Factory values come from catalog/defaults.yaml (corrected by src/xairsim/data/factory.yaml).
Usage: python tools/build_catalog.py [--check]   (--check: fail if output is stale)
"""
import sys
from pathlib import Path

import yaml

ROOT_PKG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_PKG / "src"))
from xairsim import factory  # noqa: E402
from xairsim.fx import FxTypes  # noqa: E402
from xairsim.templates import expand  # noqa: E402

ROOT = Path(__file__).resolve().parents[1] / "catalog"
SRC = ROOT / "src"
OUT = ROOT_PKG / "src" / "xairsim" / "data" / "xr18-catalog.yaml"   # shipped in the wheel
DEFAULTS = ROOT / "defaults.yaml"   # factory value of every parameter that is known (path -> value)
ACCESS = {"rw", "ro", "wo"}
STATUS = {"unused"}
TYPES = {"i", "f", "s", "x", "ssss", "sss", ""}


def parse_scale(text: str) -> dict:
    if text == "fader":
        return {"kind": "fader", "min": "-inf", "max": 10}
    kind, lo, hi = text.split()
    num = lambda s: float(s) if "." in s else int(s)
    return {"kind": kind, "min": num(lo), "max": num(hi)}


def make_entry(e: dict, path: str, noun: str, defaults: dict) -> dict:
    out = {"path": path, "type": e["t"], "access": e.get("a", "rw")}
    if "s" in e:
        out["scale"] = parse_scale(e["s"])
    if "e" in e:
        out["enum"] = e["e"]
    if "r" in e:
        lo, hi = e["r"].split()
        out["range"] = [int(lo), int(hi)]
    if "b" in e:
        out["bitmask"] = e["b"]
    if "q" in e:
        out["steps"] = e["q"]
    if "l" in e:
        out["maxlen"] = e["l"]
    if "u" in e:
        out["units"] = e["u"]
    out["desc"] = e["d"].replace("<noun>", noun)
    out["source"] = e.get("src", defaults.get("src", "doc"))
    if e.get("st") or defaults.get("st"):
        out["status"] = e.get("st") or defaults["st"]
    if e.get("v") or defaults.get("v"):
        out["verify"] = True
    note = " ".join(x for x in (e.get("n"), defaults.get("n")) if x)
    if note:
        out["notes"] = note
    return out


def validate(entries: list[dict], enums: dict) -> list[str]:
    errs, seen = [], set()
    for e in entries:
        p = e["path"]
        if p in seen:
            errs.append(f"duplicate path {p}")
        seen.add(p)
        if e.get("status", "unused") not in STATUS:
            errs.append(f"{p}: bad status {e['status']!r}")
        if e["type"] not in TYPES:
            errs.append(f"{p}: bad type {e['type']!r}")
        if e["access"] not in ACCESS:
            errs.append(f"{p}: bad access {e['access']!r}")
        if e["type"] == "f" and "scale" not in e:
            errs.append(f"{p}: float without scale")
        if "maxlen" in e and (e["type"] != "s" or not isinstance(e["maxlen"], int) or e["maxlen"] < 1):
            errs.append(f"{p}: maxlen (l) needs a string and an integer >= 1")
        if "steps" in e and (e["type"] != "f" or not isinstance(e["steps"], int) or e["steps"] < 2):
            errs.append(f"{p}: steps (q) needs a float and an integer >= 2")
        if e["type"] == "i" and not ({"enum", "range", "bitmask"} & e.keys()):
            errs.append(f"{p}: int without enum/range/bitmask")
        if "enum" in e and e["enum"] not in enums:
            errs.append(f"{p}: unknown enum {e['enum']}")
        if "<" in e["desc"] or "{" in p or "$" in p:
            errs.append(f"{p}: unexpanded template")
    return errs


def apply_defaults(entries: list[dict], defaults: dict) -> None:
    """Attach the observed factory values; those paths become source: hw."""
    for e in entries:
        if e["path"] in defaults:
            e["default"] = defaults[e["path"]]
            e["source"] = "hw"


def apply_factory(entries: list[dict], fx_types: list[dict]) -> None:
    """The catalog default is the FACTORY value: catalog/defaults.yaml corrected by the rules of data/factory.yaml."""
    base = {e["path"]: e["default"] for e in entries if "default" in e}
    values = factory.compute(base, factory.load_rules(), FxTypes(fx_types))
    for e in entries:
        if e["path"] in base:
            e["default"] = values[e["path"]]


def attach_fx_params(fx_types: list[dict], fx_params: dict, enums: dict) -> list[str]:
    """Add `params` (name, scale | enum, units, notes, status, verify) to the fx_types that have a parameter list."""
    errs, by_id = [], {t["id"]: t for t in fx_types}
    for tid, plist in fx_params.items():
        t = by_id.get(tid)
        if t is None or len(plist) != len(t["tags"]):
            errs.append(f"fx_params {tid}: no such type or wrong number of parameters")
            continue
        out = []
        for e in plist:
            x = {"name": e["n"]}
            if "s" in e:
                x["scale"] = parse_scale(e["s"])
            if "q" in e:
                if "s" not in e or not isinstance(e["q"], int) or e["q"] < 2:
                    errs.append(f"fx_params {tid} {e['n']}: steps (q) needs a float and an integer >= 2")
                x["steps"] = e["q"]
            if "e" in e:
                if e["e"] not in enums:
                    errs.append(f"fx_params {tid} {e['n']}: unknown enum {e['e']}")
                x["enum"] = e["e"]
            for src, dst in (("u", "units"), ("notes", "notes"), ("st", "status")):
                if src in e:
                    x[dst] = e[src]
            if e.get("v"):
                x["verify"] = True
            out.append(x)
        t["params"] = out
    return errs


def build() -> tuple[str, int]:
    docs = [yaml.safe_load(f.read_text()) for f in sorted(SRC.glob("*.yaml"))]
    enums, blocks, scales = {}, {}, {}
    for d in docs:
        enums.update(d.get("enums", {}))
        blocks.update(d.get("blocks", {}))
        scales.update(d.get("scales", {}))
    entries, commands, candidates, fx_types, fx_params = [], [], [], [], {}
    for d in docs:
        fx_types += d.get("fx_types", [])
        fx_params.update(d.get("fx_params", {}))
        for u in d.get("uses", []):
            skip = set(u.get("skip", []))
            for b in blocks[u["block"]]:
                rel = b["p"]
                if rel in skip:
                    continue
                for k, v in u.get("vars", {}).items():
                    rel = rel.replace("$" + k, v)
                for path in expand(u["at"] + "/" + rel):
                    entries.append(make_entry(b, path, u["noun"], u))
        for e in d.get("params", []):
            for path in expand(e["p"]):
                entries.append(make_entry(e, path, "", {}))
        for e in d.get("commands", []):
            commands.append(make_entry(e, e["p"], "", {}))
        for c in d.get("candidates", []):
            candidates += expand(c)
    if fx_types:        # /fx/N/type is labelled with the FX codes (index = type id)
        if [t["id"] for t in fx_types] != list(range(len(fx_types))):
            sys.exit("catalog errors:\n  fx_types ids must be 0..n-1 in order")
        enums["fxtype"] = " ".join(t["code"] for t in fx_types)
    if DEFAULTS.exists():
        apply_defaults(entries, yaml.safe_load(DEFAULTS.read_text()))
        apply_factory(entries, fx_types)
    errs = validate(entries, enums) + attach_fx_params(fx_types, fx_params, enums)
    if errs:
        sys.exit("catalog errors:\n  " + "\n  ".join(errs))
    known = {e["path"] for e in entries}
    candidates = sorted(set(candidates) - known)
    entries.sort(key=lambda e: e["path"])
    dump = lambda o: yaml.safe_dump(o, sort_keys=False, width=10**6).rstrip("\n")
    flow = lambda o: yaml.safe_dump(o, default_flow_style=True, sort_keys=False, width=10**6).strip()
    lines = [
        "# GENERATED by tools/build_catalog.py from catalog/src/*.yaml and catalog/defaults.yaml - do not edit.",
        "# scale: min = engineering value at float 0.0, max = value at 1.0 (kind lin|log|fader). steps: the console keeps the float on a grid of that many values (k / (steps - 1), rounded to nearest). maxlen: longest string the console keeps (longer ones are truncated).",
        "# source: doc | inferred | hw (verified on hardware). verify: true = still to confirm. status: unused = answers, no function on the XR18.",
        dump({"meta": {"model": "XR18", "firmware_target": "1.26", "osc_port": 10024,
                       "param_count": len(entries)}}),
        dump({"enums": {k: v.split() for k, v in enums.items()}}),
        dump({"scales": scales}),
        "fx_types:", *("- " + flow(t) for t in fx_types),
        "commands:", *("- " + flow(c) for c in commands),
        "candidates:", *("- " + c for c in candidates),
        "params:", *("- " + flow(e) for e in entries),
    ]
    return "\n".join(lines) + "\n", len(entries)


if __name__ == "__main__":
    text, n = build()
    if "--check" in sys.argv:
        sys.exit(0 if OUT.exists() and OUT.read_text() == text else "catalog is stale")
    OUT.write_text(text)
    print(f"wrote {OUT.relative_to(ROOT_PKG)}: {n} parameters")
