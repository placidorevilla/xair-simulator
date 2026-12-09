#!/usr/bin/env python3
"""Read-only probe of a real XR18 (or the simulator): GET every catalog path, save the replies.

  python tools/probe.py dump --host 192.168.1.50 [--candidates] [--out probe-dump.yaml]
  python tools/probe.py raw  --host 192.168.1.50 /meters s /meters/1 [--seconds 3]
  python tools/probe.py nodeorder --host 192.168.1.50 [--write --i-saved-a-snapshot] [--out nodeorder.yaml]

`dump` only sends queries (messages without arguments); it never changes mixer state.
`nodeorder` is the only WRITING command: for every node whose argument order is still assumed (`conf: prior`
in src/xairsim/data/nodes.yaml) it changes one leaf at a time, reads the node and sees which argument moved, then puts the
leaf back. Without `--write` it only lists what it would do. Needs `--i-saved-a-snapshot` (your safety net).
Output YAML maps path -> [type tags, values] (or null when the mixer did not answer).
"""
import argparse
import select
import socket
import sys
import time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from xairsim import osc  # noqa: E402

CATALOG = Path(__file__).resolve().parents[1] / "src" / "xairsim" / "data" / "xr18-catalog.yaml"


def make_socket() -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("", 0))
    return s


def collect(sock: socket.socket, wait: float, into: dict) -> None:
    end = time.time() + wait
    while (left := end - time.time()) > 0:
        if not select.select([sock], [], [], left)[0]:
            break
        data, _ = sock.recvfrom(65535)
        try:
            for m in osc.decode(data):
                into[m.address] = [m.tags, [v.hex() if isinstance(v, bytes) else v for v in m.args]]
        except Exception as exc:  # keep probing; record the problem
            into.setdefault("_decode_errors", []).append(f"{exc}: {data[:40]!r}")


def cmd_dump(a) -> None:
    from xairsim.catalog import Catalog
    cat = Catalog.load(model=a.model).export()            # the addresses of the console that is probed (docs/MODELS.md)
    paths = [p["path"] for p in cat["params"] if p["access"] != "wo"]
    if a.candidates:
        paths += cat["candidates"]
    addr = (a.host, a.port)
    sock, got = make_socket(), {}
    for cmd in ("/xinfo", "/status", "/info"):
        sock.sendto(osc.encode(cmd), addr)
    collect(sock, 1.0, got)
    for attempt in range(1 + a.retries):
        todo = [p for p in paths if p not in got]
        print(f"pass {attempt + 1}: {len(todo)} paths to query", file=sys.stderr)
        for i in range(0, len(todo), a.batch):
            for p in todo[i:i + a.batch]:
                sock.sendto(osc.encode(p), addr)
            collect(sock, a.wait, got)
    result = {p: got.get(p) for p in paths}
    result.update({k: v for k, v in got.items() if k not in result})  # unsolicited/extra replies
    Path(a.out).write_text(yaml.safe_dump(result, sort_keys=False, width=10**6))
    missing = sum(1 for p in paths if result[p] is None)
    print(f"wrote {a.out}: {len(paths) - missing}/{len(paths)} paths answered", file=sys.stderr)


def cmd_raw(a) -> None:
    """Send one message; print every raw reply (hex + decoded) for N seconds."""
    args = []
    it = iter(a.items)
    for tag in it:
        val = next(it)
        args.append(int(val) if tag == "i" else float(val) if tag == "f" else val)
    sock = make_socket()
    sock.sendto(osc.encode(a.address, *args), (a.host, a.port))
    end = time.time() + a.seconds
    while (left := end - time.time()) > 0:
        if select.select([sock], [], [], left)[0]:
            data, _ = sock.recvfrom(65535)
            print(f"{len(data)} bytes: {data[:96].hex()}")
            try:
                print("   ", osc.decode(data)[0].address, osc.decode(data)[0].tags)
            except Exception as exc:
                print("    (undecodable)", exc)


SKIP_NODEORDER = ("/-prefs", "/-snap", "/-stat", "/config/chlink", "/config/buslink", "/config/linkcfg")


class Mixer:
    """Tiny blocking OSC client: get(path) -> (tags, args) or None; put(path, tag, value)."""

    def __init__(self, host: str, port: int, wait: float = 0.5):
        self.addr, self.wait, self.sock = (host, port), wait, make_socket()

    def get(self, path: str):
        self.sock.sendto(osc.encode(path), self.addr)
        got: dict = {}
        end = time.time() + self.wait
        while path not in got and (left := end - time.time()) > 0:     # stop at the answer, not at the deadline
            self._one(got, left)
        return got.get(path)

    def _one(self, got: dict, left: float) -> None:
        if select.select([self.sock], [], [], left)[0]:
            data, _ = self.sock.recvfrom(65535)
            for m in osc.decode(data):
                got[m.address] = [m.tags, list(m.args)]

    def put(self, path: str, tag: str, value) -> None:
        cast = {"i": int, "f": float, "s": str}[tag]
        self.sock.sendto(osc.encode(path, cast(value)), self.addr)
        time.sleep(0.05)


def _other_value(tag: str, v, limit):
    """A value different from v that the leaf accepts (limit = (lo, hi) for ints)."""
    if tag == "s":
        return "Z" if v != "Z" else "Y"
    if tag == "f":
        return 0.25 if abs(v - 0.25) > 0.1 else 0.75
    lo, hi = limit
    return lo if v != lo else hi


def nodeorder(mixer: Mixer, nodes, catalog, write: bool, include_all: bool = False) -> dict:
    """Return {node template path: {"expected": [...], "observed": [...], "ok": bool}} for the `prior` nodes."""
    seen, report = set(), {}
    for path, node in sorted(nodes.by_path.items()):
        shape = "".join("N" if c.isdigit() else c for c in path)
        if node.conf != "prior" or shape in seen or (not include_all and path.startswith(SKIP_NODEORDER)):
            continue
        seen.add(shape)
        leaves = [(i, k) for i, k in enumerate(node.leaves) if k in catalog.params and catalog.params[k].access == "rw"]
        if not write:
            report[path] = {"would_write": [k for _, k in leaves]}
            continue
        base = mixer.get(path)
        if base is None:
            report[path] = {"error": "node query not answered"}
            continue
        observed = [None] * len(node.leaves)
        for i, key in leaves:
            p = catalog.params[key]
            hit = mixer.get(key)
            if not hit or p.type not in "ifs":
                continue
            old = hit[1][0]
            mixer.put(key, p.type, _other_value(p.type, old, p.int_limits()))
            after = mixer.get(path)
            mixer.put(key, p.type, old)                       # always restore
            if after:
                moved = [j for j, (a, b) in enumerate(zip(base[1], after[1])) if a != b]
                observed[i] = moved[0] if len(moved) == 1 else moved
        report[path] = {"expected": [i for i, _ in leaves], "observed": [observed[i] for i, _ in leaves]}
        report[path]["ok"] = report[path]["expected"] == report[path]["observed"]
    return report


def cmd_nodeorder(a) -> None:
    if a.write and not a.i_saved_a_snapshot:
        sys.exit("refusing to write: save a snapshot on the mixer first, then add --i-saved-a-snapshot")
    from xairsim.catalog import Catalog
    from xairsim.nodes import Nodes
    report = nodeorder(Mixer(a.host, a.port), Nodes.load(), Catalog.load(model=a.model), a.write, a.include_all)
    Path(a.out).write_text(yaml.safe_dump(report, sort_keys=False, width=10**6))
    bad = [p for p, r in report.items() if r.get("ok") is False or "error" in r]
    print(f"wrote {a.out}: {len(report)} nodes, {len(bad)} with a different order or an error: {bad}", file=sys.stderr)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", required=True)
    ap.add_argument("--port", type=int, default=10024)
    ap.add_argument("--model", default="XR18", help="console that is probed (XR18, X18, MR18, XR16, XR12, MR12): selects the catalog to compare with")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dump")
    d.add_argument("--out", default="probe-dump.yaml")
    d.add_argument("--candidates", action="store_true", help="also probe paths not in the doc")
    d.add_argument("--batch", type=int, default=25, help="queries sent before listening")
    d.add_argument("--wait", type=float, default=0.15, help="seconds to listen per batch")
    d.add_argument("--retries", type=int, default=2)
    r = sub.add_parser("raw")
    r.add_argument("address")
    r.add_argument("items", nargs="*", help="pairs: TAG VALUE (i/f/s)")
    r.add_argument("--seconds", type=float, default=3)
    n = sub.add_parser("nodeorder", help="WRITES: verify the argument order of the assumed node layouts")
    n.add_argument("--write", action="store_true", help="really change leaves (they are restored afterwards)")
    n.add_argument("--i-saved-a-snapshot", action="store_true")
    n.add_argument("--include-all", action="store_true", help="also /-prefs, /-snap, /-stat and link config (side effects!)")
    n.add_argument("--out", default="nodeorder.yaml")
    a = ap.parse_args()
    {"dump": cmd_dump, "raw": cmd_raw, "nodeorder": cmd_nodeorder}[a.cmd](a)


if __name__ == "__main__":
    main()
