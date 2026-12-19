"""Stereo links (/config/chlink/N-M, /config/buslink/N-M) and their side effects.

Observed on a real XR18 (fw 1.26), see docs/PROTOCOL.md:
  * switching /config/chlink/7-8 on makes the mixer copy the odd channel onto the even one and push every
    leaf of the even channel that changed: config/color, preamp/*, headamp gain+phantom, gate/*, dyn/*,
    eq/*, mix/on, mix/fader. NOT copied: name, insrc/rtnsrc, insert, grp/*, automix.
  * the pan of the pair is reset to hard left (odd) / hard right (even), for mix/pan and the odd sends'
    pan (01, 03, 05); both channels are pushed.
  * while a pair is linked a change of mix/NN/tap on one channel is pushed for the partner too.
Also observed on the real mixer: solo (/-stat/solosw/01..16 = channels, 40..45 = buses), mix/lr (LR assign),
grp/mute and grp/dca are linked too; solo also drives /-stat/solo (global flag, pushed by the mixer).
Bus links (/config/buslink/N-M): confirmed on the real mixer, they behave exactly like channel
links, with the same side effects on the same parameters wherever the bus has them (color, dyn, eq, mix on/fader, mix/lr,
grp/mute, grp/dca, solo, pan reset); buses have no preamp, gate, sends or insert copy. Edits mirror symmetrically.
Sends to linked buses (user report): while /config/buslink/N-M is on, a change of the level, the group switch or the tap
of send N of a channel or return is copied to send M of the same strip and vice versa (also pushed); switching the link on copies
every send of the odd bus onto the even bus (user report, same assumption for the tap). Mute groups
(/config/mute/1..4, see mute_group): switching a group makes every strip assigned to it (grp/mute bit) follow with mix/on.
Assumptions (not verified on a real console): the same mirroring applies to every leaf of the linked groups below
(/config/linkcfg/{preamp,eq,dyn,fdrmute} switch the groups off), to sends level/grpon, and to the bus GEQ (a bus-only
leaf group that has no channel counterpart).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# (linkcfg key or "always", patterns on the part after /ch/NN/ or /bus/N/)
CH_GROUPS = (
    ("always", (r"config/color",)),
    ("preamp", (r"preamp/.*",)),
    ("dyn", (r"gate/.*", r"dyn/.*")),
    ("eq", (r"eq/.*",)),
    ("fdrmute", (r"mix/on", r"mix/fader", r"mix/\d\d/(level|grpon|tap)")),
    ("always", (r"mix/lr", r"grp/(mute|dca)")),      # LR assign, mute groups, DCA
)
BUS_GROUPS = (
    ("always", (r"config/color",)),
    ("dyn", (r"dyn/.*",)),
    ("eq", (r"eq/\d/.*", r"eq/on", r"eq/mode", r"geq/.*")),   # geq: assumption
    ("fdrmute", (r"mix/on", r"mix/fader")),
    ("always", (r"mix/lr", r"grp/(mute|dca)")),
)
HEADAMP_LEAVES = ("gain", "phantom")           # follow the "preamp" group of channels 1..16
PAN_RE = re.compile(r"mix/pan|mix/(01|03|05)/pan")
LINK_KEY = re.compile(r"/config/(ch|bus)link/(\d+)-\d+")
STRIP = re.compile(r"^/(ch|bus|headamp)/(\d+)/(.+)$")
KINDS = {"ch": (16, CH_GROUPS, "chlink"), "bus": (6, BUS_GROUPS, "buslink")}


@dataclass(frozen=True)
class Link:
    kind: str                  # ch | bus
    odd: int
    key: str                   # /config/chlink/7-8


def pair_of(kind: str, n: int) -> Link:
    odd = n if n % 2 else n - 1
    return Link(kind, odd, f"/config/{KINDS[kind][2]}/{odd}-{odd + 1}")


def _strip_path(kind: str, n: int, rest: str) -> str:
    return f"/{kind}/{n:02d}/{rest}" if kind == "ch" else f"/{kind}/{n}/{rest}"


def classify(path: str):
    """-> (kind, strip number, group key or 'pan', rest) for a leaf that takes part in a link, else None."""
    m = STRIP.match(path)
    if not m:
        return None
    kind, n, rest = m.group(1), int(m.group(2)), m.group(3)
    if kind == "headamp":
        return ("ch", n, "preamp", rest) if n <= 16 and rest in HEADAMP_LEAVES else None
    limit, groups, _ = KINDS[kind]
    if not 1 <= n <= limit:
        return None
    if PAN_RE.fullmatch(rest):
        return kind, n, "pan", rest
    for cfg, patterns in groups:
        if any(re.fullmatch(p, rest) for p in patterns):
            return kind, n, cfg, rest
    return None


def _partner_path(path: str, kind: str, n: int, rest: str, to: int) -> str:
    if path.startswith("/headamp/"):
        return f"/headamp/{to:02d}/{rest}"
    return _strip_path(kind, to, rest)


def _enabled(values: dict, group: str) -> bool:
    return group in ("always", "pan") or bool(values.get(f"/config/linkcfg/{group}", 1))


SOLO = re.compile(r"/-stat/solosw/(\d\d)")
SEND = re.compile(r"(/(?:ch/\d\d|rtn/(?:\d|aux))/mix/)(0[1-6])/(level|grpon|tap)")
MUTE_GROUP = re.compile(r"/config/mute/([1-4])")
HARD_MUTE = "/-prefs/hardmute"


def send_mirror(values: dict, path: str):
    """A bus send (level, grpon, tap) of a channel or return changed: (path, value) of the send to the linked bus, or None."""
    m = SEND.fullmatch(path)
    if not m:
        return None
    bus = int(m.group(2))
    link = pair_of("bus", bus)
    if not values.get(link.key):
        return None
    other = bus + 1 if bus == link.odd else bus - 1
    target = f"{m.group(1)}{other:02d}/{m.group(3)}"
    if target not in values or values[target] == values[path]:
        return None
    return target, values[path]


def mute_group(values: dict, path: str) -> list[tuple[str, object]]:
    """/config/mute/N was switched: set mix/on of every strip assigned to the group (grp/mute bit N-1) to the new
    state (group on = muted = mix/on 0). Returns the changed (path, value) in catalog order; the values are updated.
    With hard mute on (/-prefs/hardmute) the console mutes internally: the members' mix/on is neither changed nor
    reported."""
    m = MUTE_GROUP.fullmatch(path)
    if not m or values.get(HARD_MUTE):
        return []
    bit, on = 1 << (int(m.group(1)) - 1), 0 if values[path] else 1
    changed = []
    for leaf, assigned in list(values.items()):
        if leaf.endswith("/grp/mute") and isinstance(assigned, int) and assigned & bit:
            target = leaf[:-len("grp/mute")] + "mix/on"
            if target in values and values[target] != on:
                values[target] = on
                changed.append((target, on))
    return changed


def cascade(values: dict, path: str) -> list[tuple[str, object]]:
    """Everything the console mirrors after `path` changed (stereo links, sends of linked buses, and the mirrors of
    those), applied to `values`; returns the (path, value) pushes in order."""
    pushes, queue = [], [path]
    while queue:
        src = queue.pop(0)
        for hit in (mirror(values, src), send_mirror(values, src)):
            if hit and values[hit[0]] != hit[1]:
                values[hit[0]] = hit[1]
                pushes.append(hit)
                queue.append(hit[0])
    return pushes


def mirror(values: dict, path: str):
    """A leaf of a linked strip was changed: return (partner path, value) to copy, or None."""
    m = SOLO.fullmatch(path)
    if m:
        n = int(m.group(1))
        kind, base = ("ch", 1) if 1 <= n <= 16 else ("bus", 40) if 40 <= n <= 45 else (None, 0)
        if kind is None:
            return None
        link = pair_of(kind, n - base + 1)
        idx = n - base + 1
        target = f"/-stat/solosw/{base + (idx + 1 if idx == link.odd else idx - 1) - 1:02d}"
        if values.get(link.key) and values.get(target) != values[path]:
            return target, values[path]
        return None
    c = classify(path)
    if c is None or c[2] == "pan":
        return None
    kind, n, group, rest = c
    link = pair_of(kind, n)
    if not values.get(link.key) or not _enabled(values, group):
        return None
    other = n + 1 if n == link.odd else n - 1
    target = _partner_path(path, kind, n, rest, other)
    if target not in values or values[target] == values[path]:
        return None
    return target, values[path]


def apply_link(values: dict, link: Link) -> list[tuple[str, object]]:
    """The pair was just switched on: copy odd -> even and reset the pan. Returns the changed leaves
    (path, value) in push order: copied leaves (headamp last), then the pans."""
    even = link.odd + 1
    changed: list[tuple[str, object]] = []

    def put(path, value):
        if path in values and values[path] != value:
            values[path] = value
            changed.append((path, value))

    copied, pans = [], []
    for path in values:                              # catalog order
        c = classify(path)
        if not c or c[0] != link.kind or c[1] != link.odd:
            continue
        if c[2] == "pan":
            pans.append(c[3])
        elif _enabled(values, c[2]):
            copied.append((path, c))
    copied.sort(key=lambda x: x[0].startswith("/headamp/"))
    for path, (kind, n, _, rest) in copied:
        put(_partner_path(path, kind, n, rest, even), values[path])
    if link.kind == "bus":                           # sends of every channel/return: odd bus -> even bus
        for path in list(values):
            m = SEND.fullmatch(path)
            if m and int(m.group(2)) == link.odd:
                put(f"{m.group(1)}{even:02d}/{m.group(3)}", values[path])
    for rest in pans:
        put(_strip_path(link.kind, link.odd, rest), 0.0)
        put(_strip_path(link.kind, even, rest), 1.0)
    return changed
