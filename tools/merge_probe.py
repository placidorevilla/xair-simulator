#!/usr/bin/env python3
"""Analyse a probe dump from a real XR18 and (optionally) adopt its values as the catalog defaults.

  python tools/merge_probe.py probe-dump.yaml            # report only
  python tools/merge_probe.py probe-dump.yaml --adopt    # write catalog/defaults.yaml (scrubbed), rebuild catalog

The dump itself is never stored in the repository: it holds identifying data (SSID, network keys, names).

Report: unanswered doc paths (do not exist on the XR18?), candidate paths that DO exist (add them to
the catalog sources), unexpected extra replies, type-tag mismatches, values outside catalog ranges.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from xairsim.catalog import Catalog  # noqa: E402


# Values that identify a unit or its owner; they are replaced, never copied into the repository.
SCRUB = [
    (re.compile(r"/-prefs/(ap|is)/(key|ssid)|/-stat/networks/\d+/ssid"), ""),
    (re.compile(r"/-prefs/ap/ssid"), "XR18-00-00-00"),    # the SSID embeds the MAC address
    (re.compile(r"/-snap/\d+/name|/-snap/name|/-snapstore/name|/-stat/tape/file|/-stat/usb/.*name|/-stat/usb/path"), ""),
]


def to_defaults(dump: dict, known: set) -> dict:
    """path -> first value, for catalog paths only, with identifying values scrubbed."""
    out = {}
    for p, hit in dump.items():
        if p in known and hit and hit[1]:
            out[p] = hit[1][0]
            for rx, repl in SCRUB:
                if rx.fullmatch(p):
                    out[p] = repl
    return dict(sorted(out.items()))


def group(paths):
    """Collapse numbered paths to 'prefix/N..M' style summaries for a short report."""
    import re
    out = {}
    for p in paths:
        out.setdefault(re.sub(r"\d+", "#", p), []).append(p)
    return [f"{k}  ({len(v)}x, e.g. {v[0]})" for k, v in sorted(out.items())]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dump")
    ap.add_argument("--adopt", action="store_true")
    a = ap.parse_args()
    dump = yaml.safe_load(Path(a.dump).read_text())
    cat = Catalog.load()
    tag = {"i": "i", "f": "f", "s": "s"}
    unanswered = [p for p, x in cat.params.items() if x.access != "wo" and dump.get(p) is None]
    cand_hit = [c for c in cat.candidates if dump.get(c)]
    extra = [p for p in dump if p not in cat.params and p not in cat.candidates and not p.startswith("_")
             and dump[p]]
    bad_tag, bad_val = [], []
    for path, x in cat.params.items():
        hit = dump.get(path)
        if not hit:
            continue
        tags, vals = hit
        if x.type in tag and tags != tag[x.type]:
            bad_tag.append(f"{path}: catalog {x.type}, mixer {tags}")
        elif vals and x.type == "i" and x.int_limits() and not x.int_limits()[0] <= vals[0] <= x.int_limits()[1]:
            bad_val.append(f"{path}: {vals[0]} outside {x.int_limits()}")
        elif vals and x.type == "f" and not 0.0 <= vals[0] <= 1.0:
            bad_val.append(f"{path}: {vals[0]} outside 0..1")
    answered = sum(1 for p, x in cat.params.items() if dump.get(p))
    print(f"catalog paths answered: {answered}/{len(cat.params)}")
    for title, items in (("UNANSWERED (maybe not on XR18)", group(unanswered)),
                         ("CANDIDATES THAT EXIST (add to catalog)", group(cand_hit)),
                         ("EXTRA REPLIES not in catalog", group(extra)),
                         ("TYPE TAG MISMATCH", bad_tag[:30]), ("VALUE OUT OF RANGE", bad_val[:30])):
        print(f"\n== {title}: {len(items)}")
        print("\n".join("  " + i for i in items[:60]))
    for k in ("/xinfo", "/status", "/info"):
        if dump.get(k):
            print(f"\n{k}: {dump[k]}")
    if a.adopt:
        dest = ROOT / "catalog" / "defaults.yaml"
        head = dest.read_text().split("\n/", 1)[0] + "\n" if dest.exists() else "# Factory values (path -> value).\n"
        dest.write_text(head + yaml.safe_dump(to_defaults(dump, set(cat.params)), sort_keys=False, width=10**6))
        subprocess.run([sys.executable, str(ROOT / "tools" / "build_catalog.py")], check=True)
        print(f"\nadopted into {dest.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
