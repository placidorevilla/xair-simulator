#!/usr/bin/env python3
"""Subscribe to a meter stream of a console (or the simulator) and print the slots that moved.

  python tools/meter_watch.py --host 192.168.1.50 --id 5 --seconds 5
  python tools/meter_watch.py --host 192.168.1.50 --id 0 --strip 16          # meter 0 for strip id 16
  python tools/meter_watch.py --host 192.168.1.50 --id 1 --all               # print every slot, not only the moving ones
  python tools/meter_watch.py --host 192.168.1.50 --id 0 --strip 8 --plain --no-renew --seconds 20   # documented "/meters" form

For every slot: label (from data/meters.yaml), last, min and max value in dB, and the number of distinct values. A slot with one
distinct value did not move. Send a known signal to ONE input/output while it runs, then read which slots follow it.
"""
import argparse
import socket
import struct
import sys
import time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from xairsim import _data, osc  # noqa: E402
from xairsim.meters import slot_labels  # noqa: E402


def labels(mid):
    return slot_labels(yaml.safe_load(_data.read_text(_data.METERS))[mid])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", required=True)
    ap.add_argument("--port", type=int, default=10024)
    ap.add_argument("--id", type=int, required=True, help="meter id 0-9")
    ap.add_argument("--strip", type=int, default=0, help="strip id (meter 0 only)")
    ap.add_argument("--seconds", type=float, default=5.0)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--plain", action="store_true", help="use `/meters /meters/N strip` instead of /batchsubscribe")
    ap.add_argument("--no-renew", action="store_true", help="never renew (shows how long a stream lives; prints when frames stop)")
    a = ap.parse_args()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(0.5)
    dest = (a.host, a.port)
    alias = f"/meters/{a.id}" if a.plain else f"meters/{a.id}"
    subscribe = (osc.encode("/meters", alias, a.strip) if a.plain
                 else osc.encode("/batchsubscribe", alias, f"/meters/{a.id}", a.strip, a.strip, 1))
    sock.sendto(subscribe, dest)
    start = time.time()
    frames, end, renew, last = [], start + a.seconds, start + 2, start
    while time.time() < end:
        if time.time() > renew:
            if not a.no_renew:
                sock.sendto(subscribe if a.plain else osc.encode("/renew", alias), dest)
            renew += 2
        try:
            m = osc.decode(sock.recvfrom(65535)[0])[0]
        except socket.timeout:
            continue
        if m.address == alias and m.args:
            n = struct.unpack("<i", m.args[0][:4])[0]
            frames.append(struct.unpack(f"<{n}h", m.args[0][4:4 + 2 * n]))
            last = time.time()
    if a.no_renew:
        print(f"last frame {last - start:.1f} s after the subscription")
    sock.sendto(osc.encode("/unsubscribe", alias), dest)
    if not frames:
        sys.exit("no meter frames received")
    names = labels(a.id)
    print(f"meters/{a.id}: {len(frames)} frames, {len(frames[0])} slots")
    for i in range(len(frames[0])):
        col = [f[i] for f in frames]
        if a.all or len(set(col)) > 1:
            print(f"{i:3d} {names.get(i, '?'):42s} last {col[-1] / 256:7.1f}  min {min(col) / 256:7.1f}  "
                  f"max {max(col) / 256:7.1f}  distinct {len(set(col))}")


if __name__ == "__main__":
    main()
