#!/usr/bin/env python3
"""Find out which parameters each snapshot scope item recalls (a real XR18 or the simulator).

Two scenes, A and B, set EVERY writable parameter to a marker value (A: floats 0.30, enums/ints about 1/3 of their range,
names "A<n>"; B: floats 0.40, about 2/3, names "B<n>"). Recalling B over A with a partial scope pushes exactly the
parameters that scope covers, with their B value.

  scope_probe.py gen    [--out DIR]                    write scene-a.yaml / scene-b.yaml (path -> value) for inspection
  scope_probe.py run    --host H --slot-a 62 --slot-b 63 --i-saved-a-snapshot [--out scope-probe.yaml]
  scope_probe.py report scope-probe.yaml               rules per parameter, differences from src/xairsim/snapscope.py
  scope_probe.py timing --host H --slot-a 62 --slot-b 63 --i-saved-a-snapshot [--out recall-timing.yaml]
                                                       when does a full recall push each group (ch, aux, lr, bus...)?
  scope_probe.py apply  --host H --scene A|B           (manual test) put a scene on the mixer, then save it yourself
  scope_probe.py log    watch.txt [--scene B]          (manual test) which parameters a recall pushed (xair_cmd.py watch output)

`run` WRITES to the mixer: it sets all parameters of the scenes (not /-prefs, /-stat, phantom power, the stereo-link switches),
saves them in the two snapshot slots (they must be empty, they are deleted at the end) and recalls slot B with 100+ different
scopes. Disconnect or mute anything that must not hear parameter changes, and save your own state in a snapshot first.
Runs: `none`/`all`, `only:<item>` (one item), `strips:<item>` (a strip item together with every parameter-selection item),
`sel:<item>` (a parameter-selection item together with every strip item). Items: see src/xairsim/snapscope.py.
"""
from __future__ import annotations

import argparse
import ast
import collections
import re
import select
import socket
import sys
import time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from xairsim import osc, snapscope  # noqa: E402
from xairsim.catalog import Catalog  # noqa: E402
from xairsim.fx import PAR, FxTypes  # noqa: E402

NEVER = re.compile(r"/-|/headamp/\d+/phantom|/config/(chlink|buslink|linkcfg)/")   # never written: status, device, safety, link side effects
FX_TYPES = {1: 7, 2: 0, 3: 26, 4: 16}                                               # the factory effect types, same in both scenes
STRIPS = range(0, 32)                                                               # ch 1-16, aux, fx rtn 1-4, bus 1-6, fx sends, lr
SELECTORS = [i for i, n in enumerate(snapscope.ITEMS) if n in
             ("Source", "Input", "Config", "EQ", "Dyn", "Fader/Pan", "Mute") or n.startswith(("Send", "SendFx"))]


# ---------------------------------------------------------------- scenes
def marker(p, which: str, n: int):
    if p.type == "s":
        return f"{which}{n % 1000}"
    if p.type == "f":
        return 0.3 if which == "A" else 0.4
    lo, hi = p.int_limits() or (0, 9)
    a, b = lo + (hi - lo) // 3, lo + 2 * (hi - lo) // 3
    if a == b:
        a, b = lo, hi
    return a if which == "A" else b


def build_scene(cat: Catalog, which: str) -> dict:
    """path -> value for every parameter the probe writes; effect types first (the parameters depend on them)."""
    scene, fx = {}, FxTypes(cat.fx_types)
    for slot, t in FX_TYPES.items():
        scene[f"/fx/{slot}/type"] = t
    n = 0
    for path, p in sorted(cat.params.items()):
        if p.access != "rw" or p.status == "unused" or NEVER.match(path) or path in scene:
            continue
        n += 1
        m = PAR.fullmatch(path)
        if m:
            tag = fx.tags(FX_TYPES[int(m.group(1))])[int(m.group(2)) - 1]
            if tag == "-":
                continue
            scene[path] = (0.3 if which == "A" else 0.4) if tag == "f" else (0 if which == "A" else 1)
        elif p.type in "ifs":
            scene[path] = marker(p, which, n)
    return scene


# ---------------------------------------------------------------- mixer connection
class Mixer:
    def __init__(self, host, port=10024, quiet=0.8, rate=400.0):
        self.addr, self.quiet, self.rate = (host, port), quiet, rate
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16 * 1024 * 1024)
        self.sock.bind(("", 0))
        self.last_renew = 0.0

    def send(self, path, *args):
        self.sock.sendto(osc.encode(path, *args), self.addr)

    def remote(self):
        if time.time() - self.last_renew > 3:                # /xremotenfb: pushes without the echo of our own sets
            self.send("/xremotenfb")
            self.last_renew = time.time()

    def drain(self, wait: float, limit: float = 30.0):
        """Everything received until `wait` seconds pass without a message (at most `limit` in total)."""
        out, end, hard = [], time.time() + wait, time.time() + limit
        while time.time() < min(end, hard):
            self.remote()
            if select.select([self.sock], [], [], 0.05)[0]:
                try:
                    out += osc.decode(self.sock.recvfrom(65535)[0])
                except Exception:
                    pass
                end = time.time() + wait
        return out

    def drain_timed(self, t0: float, wait: float, limit: float = 90.0):
        """Like `drain`, but returns [(seconds since t0, message)]; waits `wait` seconds of silence (a recall can pause)."""
        out, end, hard = [], time.time() + wait, time.time() + limit
        while time.time() < min(end, hard):
            self.remote()
            if select.select([self.sock], [], [], 0.05)[0]:
                now = time.time()
                try:
                    out += [(now - t0, m) for m in osc.decode(self.sock.recvfrom(65535)[0])]
                except Exception:
                    pass
                end = now + wait
        return out

    def get(self, path):
        self.send(path)
        end = time.time() + 1.0
        while time.time() < end:
            for m in self.drain(0.05, 0.2):
                if m.address == path and m.args:
                    return m.args[0]
        return None

    def apply(self, scene: dict) -> dict:
        """Write a scene; returns {path: value read back} for the paths that did not take."""
        self.remote()
        for i, (path, v) in enumerate(scene.items(), 1):
            self.send(path, v)
            if self.rate and i % 20 == 0:
                time.sleep(20 / self.rate)
                self.drain(0.0)
        self.drain(self.quiet)
        got = {}                                            # read back, queries sent in paced bursts
        for i, path in enumerate(scene, 1):
            self.send(path)
            if self.rate and i % 20 == 0:
                time.sleep(20 / self.rate)
                got.update({m.address: m.args[0] for m in self.drain(0.0) if m.args})
        got.update({m.address: m.args[0] for m in self.drain(self.quiet) if m.args})
        return {path: got.get(path) for path, v in scene.items()
                if path not in got or not _same(got[path], v)}

    def snapshot(self, cmd, slot, scope=None, name=None):
        if name is not None:
            self.send("/-snap/name", name)
        if scope is not None:
            self.send(f"/-snap/{slot:02d}/scope", scope)
        self.drain(0.2)
        self.send(f"/-snap/{cmd}", slot)
        return self.drain(self.quiet)


# ---------------------------------------------------------------- runs
def scope_of(*indexes) -> str:
    return "".join("+" if i in indexes else "-" for i in range(snapscope.SIZE))


def run_list(items: list[str] | None = None) -> dict[str, str]:
    runs = {"none": scope_of(), "all": snapscope.SCOPE_ALL}
    pick = lambda name: items is None or name in items
    for i, name in enumerate(snapscope.ITEMS):
        if pick(name):
            runs[f"only:{name}"] = scope_of(i)
            if i in STRIPS:
                runs[f"strips:{name}"] = scope_of(i, *SELECTORS)
            if i in SELECTORS:
                runs[f"sel:{name}"] = scope_of(i, *STRIPS)
    return runs


def run_probe(mx: Mixer, slot_a: int, slot_b: int, items=None, log=print) -> dict:
    cat = Catalog.load()
    scene_a, scene_b = build_scene(cat, "A"), build_scene(cat, "B")
    for slot in (slot_a, slot_b):
        if mx.get(f"/-snap/{slot:02d}/name") not in ("", None):
            raise SystemExit(f"snapshot slot {slot} is not empty; choose other slots")
    result = {"scenes": {"A": len(scene_a), "B": len(scene_b)}, "not_applied": {}, "runs": {}}
    for which, scene, slot in (("A", scene_a, slot_a), ("B", scene_b, slot_b)):
        log(f"applying scene {which} ({len(scene)} parameters)")
        result["not_applied"][which] = mx.apply(scene)
        log(f"  {len(result['not_applied'][which])} did not take (linked, derived, quantized)")
        mx.snapshot("save", slot, snapscope.SCOPE_ALL, f"scope{which}")
    try:
        for name, scope in run_list(items).items():
            mx.snapshot("load", slot_a, snapscope.SCOPE_ALL)           # back to scene A
            mx.send(f"/-snap/{slot_b:02d}/scope", scope)
            mx.drain(0.2)
            mx.send("/-snap/load", slot_b)
            got = {}
            for m in mx.drain(mx.quiet):
                if m.address in scene_b:
                    got[m.address] = m.args[0]
            hits = sorted(p for p, v in got.items() if _same(v, scene_b[p]))
            result["runs"][name] = {"scope": scope, "recalled": hits,
                                    "other": sorted(p for p in got if p not in hits)}
            log(f"{name:24} {len(hits):5} recalled")
    finally:
        for slot in (slot_a, slot_b):
            mx.send(f"/-snap/{slot:02d}/scope", snapscope.SCOPE_ALL)
            mx.drain(0.2)
            mx.send("/-snap/delete", slot)
            mx.drain(0.4)
    return result


def _same(a, b) -> bool:
    return abs(a - b) < 0.01 if isinstance(a, float) or isinstance(b, float) else a == b


# ---------------------------------------------------------------- recall timing
def group_of(path: str) -> str:
    """Strip-level group of a path: /ch/01, /rtn/aux, /bus/3, /lr, /fx/2, /headamp/05, /routing, /config ..."""
    parts = path.split("/")
    if parts[1] in ("ch", "bus", "rtn", "fx", "headamp", "fxsend", "dca") and len(parts) > 2:
        return "/".join(parts[:3])
    return "/" + parts[1]


def timing_summary(events: list) -> dict:
    """[(t, path)] -> {group: {first, last, n}} in order of first push, plus the fader pushes by name."""
    groups: dict = {}
    for t, path in events:
        g = groups.setdefault(group_of(path), {"first": round(t, 3), "last": round(t, 3), "n": 0})
        g["last"], g["n"] = round(t, 3), g["n"] + 1
    faders = {p: round(t, 3) for t, p in events if re.fullmatch(r"/(ch/\d+|bus/\d+|rtn/(\d+|aux)|lr|fxsend/\d+)/mix/fader", p)}
    return {"groups": groups, "faders": faders}


def run_timing(mx: Mixer, slot_a: int, slot_b: int, silence: float = 5.0, log=print) -> dict:
    """Recall scene B over scene A with every scope item and time each pushed leaf (needs the same free slots as `run`)."""
    cat = Catalog.load()
    scene_a, scene_b = build_scene(cat, "A"), build_scene(cat, "B")
    for slot in (slot_a, slot_b):
        if mx.get(f"/-snap/{slot:02d}/name") not in ("", None):
            raise SystemExit(f"snapshot slot {slot} is not empty; choose other slots")
    for which, scene, slot in (("A", scene_a, slot_a), ("B", scene_b, slot_b)):
        log(f"applying scene {which} ({len(scene)} parameters)")
        mx.apply(scene)
        mx.snapshot("save", slot, snapscope.SCOPE_ALL, f"scope{which}")
    try:
        mx.snapshot("load", slot_a, snapscope.SCOPE_ALL)
        mx.drain(silence)                                               # let the recall of A finish completely
        mx.send(f"/-snap/{slot_b:02d}/scope", snapscope.SCOPE_ALL)
        mx.drain(0.2)
        t0 = time.time()
        mx.send("/-snap/load", slot_b)
        got = [(t, m.address) for t, m in mx.drain_timed(t0, silence) if m.args]
    finally:
        for slot in (slot_a, slot_b):
            mx.send(f"/-snap/{slot:02d}/scope", snapscope.SCOPE_ALL)
            mx.drain(0.2)
            mx.send("/-snap/delete", slot)
            mx.drain(0.4)
    got = [(t, p) for t, p in got if p in scene_b]
    log(f"{len(got)} leaves pushed over {got[-1][0] if got else 0:.1f} s")
    return {"silence": silence, **timing_summary(got), "events": [[round(t, 3), p] for t, p in got]}


# ---------------------------------------------------------------- analysis
def pattern(path: str) -> str:
    return re.sub(r"/(\d+|aux)(?=/|$)", "/N", path)


def derive(result: dict) -> dict[str, list[int]]:
    """path -> scope item indexes that must ALL be included for a recall to touch it ([] = never in any run)."""
    runs, names = result["runs"], snapscope.ITEMS
    touched = collections.defaultdict(lambda: collections.defaultdict(set))
    for run, r in runs.items():
        kind, _, item = run.partition(":")
        for p in r["recalled"]:
            touched[p][kind].add(names.index(item) if item else -1)
    rules = {}
    for p, t in touched.items():
        if t.get("only"):
            rules[p] = sorted(t["only"])                    # one item is enough (any of them)
        else:
            rules[p] = sorted(t.get("strips", set()) | t.get("sel", set()))
    return rules


def report(result: dict) -> str:
    out, rules = [], derive(result)
    runs = result["runs"]
    out.append(f"runs {len(runs)}; scene sizes {result['scenes']}; not applied: "
               + ", ".join(f"{k} {len(v)}" for k, v in result["not_applied"].items()))
    if "none" in runs and runs["none"]["recalled"]:
        out.append(f"!! scope 'none' still recalled {len(runs['none']['recalled'])} parameters")
    if "all" in runs:
        every = set(runs["all"]["recalled"])
        out.append(f"scope 'all' recalled {len(every)} parameters; never recalled in any run: "
                   f"{len(set(result['not_applied'].get('B', {})))} not applied + see below")
    groups = collections.defaultdict(list)
    for p, items in rules.items():
        groups[(pattern(p), tuple(items))].append(p)
    out.append("\n== observed (path pattern: required items) vs the simulator's assumption (snapscope.items_of)")
    diffs = 0
    for (pat, items), paths in sorted(groups.items()):
        names = [snapscope.ITEMS[i] for i in items]
        assumed = snapscope.items_of(paths[0])
        mism = set(items) != set(assumed)
        mark = "  <-- differs" if mism else ""
        diffs += bool(mism)
        out.append(f"  {pat:44} {len(paths):4}x  observed {names if len(names) < 8 else str(len(names)) + ' items'}"
                   f"  assumed {[snapscope.ITEMS[i] for i in assumed]}{mark}")
    out.append(f"\n{diffs} pattern(s) differ from the assumption")
    return "\n".join(out)


def parse_log(text: str) -> dict:
    """xair_cmd.py watch output -> {path: first value}"""
    got = {}
    for line in text.splitlines():
        m = re.match(r"(/\S+) (\[.*?\])(?:\s|$)", line)
        if m:
            try:
                got[m.group(1)] = ast.literal_eval(m.group(2))[0]
            except (ValueError, SyntaxError, IndexError):
                pass
    return got


# ---------------------------------------------------------------- CLI
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gen")
    g.add_argument("--out", default=".")
    for name in ("run", "apply", "timing"):
        s = sub.add_parser(name)
        s.add_argument("--host", required=True)
        s.add_argument("--port", type=int, default=10024)
        s.add_argument("--rate", type=float, default=400.0, help="messages per second while writing (0 = unlimited)")
        s.add_argument("--i-saved-a-snapshot", action="store_true", required=True)
    t = sub.choices["timing"]
    t.add_argument("--slot-a", type=int, default=62)
    t.add_argument("--slot-b", type=int, default=63)
    t.add_argument("--silence", type=float, default=5.0, help="seconds without a push that end the recall (default 5)")
    t.add_argument("--out", default="recall-timing.yaml")
    r = sub.choices["run"]
    r.add_argument("--slot-a", type=int, default=62)
    r.add_argument("--slot-b", type=int, default=63)
    r.add_argument("--items", help="comma separated item names (default: all 59)")
    r.add_argument("--out", default="scope-probe.yaml")
    sub.choices["apply"].add_argument("--scene", choices=["A", "B"], required=True)
    sub.add_parser("report").add_argument("file")
    lg = sub.add_parser("log")
    lg.add_argument("file")
    lg.add_argument("--scene", default="B", choices=["A", "B"])
    a = ap.parse_args()
    cat = Catalog.load()
    if a.cmd == "gen":
        for w in "AB":
            Path(a.out, f"scene-{w.lower()}.yaml").write_text(yaml.safe_dump(build_scene(cat, w), sort_keys=False))
        print("written scene-a.yaml and scene-b.yaml")
    elif a.cmd == "apply":
        bad = Mixer(a.host, a.port, rate=a.rate).apply(build_scene(cat, a.scene))
        print(f"scene {a.scene} applied; {len(bad)} parameters did not take: {sorted(bad)[:10]}")
    elif a.cmd == "run":
        res = run_probe(Mixer(a.host, a.port, rate=a.rate), a.slot_a, a.slot_b, a.items.split(",") if a.items else None)
        Path(a.out).write_text(yaml.safe_dump(res, sort_keys=False))
        print(f"written {a.out}; now: scope_probe.py report {a.out}")
    elif a.cmd == "timing":
        res = run_timing(Mixer(a.host, a.port, rate=a.rate), a.slot_a, a.slot_b, a.silence)
        Path(a.out).write_text(yaml.safe_dump(res, sort_keys=False))
        for g, v in res["groups"].items():
            print(f"{g:16} first {v['first']:7.3f} s  last {v['last']:7.3f} s  n={v['n']}")
        print(f"written {a.out}")
    elif a.cmd == "report":
        print(report(yaml.safe_load(Path(a.file).read_text())))
    else:
        scene = build_scene(cat, a.scene)
        got = parse_log(Path(a.file).read_text())
        hit = sorted(p for p, v in got.items() if p in scene and _same(v, scene[p]))
        by = collections.Counter(pattern(p) for p in hit)
        print(f"{len(hit)} parameters recalled with their scene {a.scene} value ({len(got)} messages in the log)")
        for pat, n in sorted(by.items()):
            print(f"  {n:4}  {pat}")


if __name__ == "__main__":
    main()
