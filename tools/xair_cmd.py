#!/usr/bin/env python3
"""Small client for an XR18 or the simulator.

  xair_cmd.py --host H get /ch/01/mix/fader
  xair_cmd.py --host H set /ch/01/mix/fader 0.5       (i/f/s inferred; override with --type)
  xair_cmd.py --host H watch [--seconds 30]           (subscribe with /xremote, print changes)
  xair_cmd.py --host H info
Replies for catalog parameters are shown with their engineering value / enum label.
"""
import argparse
import select
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from xairsim import osc  # noqa: E402
from xairsim.catalog import Catalog  # noqa: E402


def describe(cat: Catalog, m: osc.Message) -> str:
    p = cat.params.get(m.address)
    text = f"{m.address} {m.args}"
    if p and m.args:
        v = m.args[0]
        if p.codec and isinstance(v, float):
            text += f"  = {p.codec.to_eng(v):.4g} {p.units}"
        elif p.enum and isinstance(v, int) and 0 <= v < len(p.enum):
            text += f"  = {p.enum[v]}"
    return text


def recv(sock, seconds):
    end = time.time() + seconds
    while (left := end - time.time()) > 0:
        if select.select([sock], [], [], left)[0]:
            yield from osc.decode(sock.recvfrom(65535)[0])


def parse_value(text, forced):
    if forced == "s":
        return text
    if forced == "i":
        return int(text)
    if forced == "f":
        return float(text)
    for conv in (int, float):
        try:
            return conv(text)
        except ValueError:
            pass
    return text


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=10024)
    ap.add_argument("--type", choices="ifs")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("get").add_argument("path")
    s = sub.add_parser("set")
    s.add_argument("path")
    s.add_argument("value")
    w = sub.add_parser("watch")
    w.add_argument("--seconds", type=float, default=30)
    sub.add_parser("info")
    a = ap.parse_args()
    cat, addr = Catalog.load(), (a.host, a.port)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    send = lambda *msg: sock.sendto(osc.encode(*msg), addr)
    if a.cmd == "get":
        send(a.path)
        wait = 1.0
    elif a.cmd == "set":
        send(a.path, parse_value(a.value, a.type))
        wait = 1.0
    elif a.cmd == "info":
        for c in ("/xinfo", "/status", "/info"):
            send(c)
        wait = 1.0
    else:
        wait = a.seconds
    if a.cmd == "watch":
        end, renew = time.time() + wait, 0.0
        while time.time() < end:
            if time.time() >= renew:
                send("/xremote")
                renew = time.time() + 8
            for m in recv(sock, 0.5):
                print(describe(cat, m), flush=True)
    else:
        got = False
        for m in recv(sock, wait):
            print(describe(cat, m))
            got = True
        if not got:
            print("(no reply)", file=sys.stderr)


if __name__ == "__main__":
    main()
