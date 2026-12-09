"""Snapshot scope: which parts of the console a snapshot saves and recalls.

A scope is a string of 59 characters, one per item, '+' (included) or '-' (excluded). The XR18 keeps two of them:

  * ``/-snap/NN/scope``      the scope the NEXT save or load of slot NN uses (clients set it before saving or loading);
  * ``/-snapstore/NN/scope`` the scope that was SAVED with the snapshot, pushed after a save (and a delete), as a
    15 character code: character c is chr(0x40 + nibble), bit n of the scope is bit n % 4 of character n // 4
    (least significant first). All 59 bits set is ``OOOOOOOOOOOOOOG``.

The order of the items and which parameters each of them recalls were measured on a real console (every writable
parameter was recalled with 108 different scopes; see `covers`). Two things were not observable and stay assumptions:
the preamp gain of channels 1-16 (`/headamp/NN/gain`) was never pushed by a recall, and the effect type and
parameters were only tested with the same type in both scenes.
"""
from __future__ import annotations

import re

_n = lambda fmt, lo, hi: [fmt.format(i) for i in range(lo, hi + 1)]

ITEMS: tuple[str, ...] = tuple(
    _n("Ch{:02d}", 1, 16) + ["Aux"] + _n("Fx{}", 1, 4)                            # inputs (21)
    + _n("Bus{}", 1, 6) + _n("FxSend{}", 1, 4) + ["LR"]                           # buses (11)
    + _n("Dca{}", 1, 4) + _n("FxSlot{}", 1, 4)                                    # global settings (8)
    + ["Source", "Input", "Config", "EQ", "Dyn"]                                  # parameter selection (5)
    + _n("Send{}", 1, 6) + _n("SendFx{}", 1, 4)                                   # sends (10)
    + ["Fader/Pan", "Mute"]                                                       # parameter selection (2)
    + ["In/Out", "GlobalConfig"]                                                  # global settings (2)
)
SIZE = len(ITEMS)                                                                 # 59
SCOPE_ALL = "+" * SIZE
CODE_LEN = 15
_IDX = {name: i for i, name in enumerate(ITEMS)}


def encode(scope: str) -> str:
    """The 15 character /-snapstore code of a 59 character scope string."""
    nibbles = [0] * CODE_LEN
    for n, flag in enumerate(scope[:SIZE]):
        if flag == "+":
            nibbles[n // 4] |= 1 << (n % 4)
    return "".join(chr(0x40 + v) for v in nibbles)


def decode(code: str) -> str:
    """Inverse of `encode` (bits beyond the 59 items are ignored)."""
    nibbles = [(ord(c) - 0x40) & 0xF for c in code[:CODE_LEN].ljust(CODE_LEN, "@")]
    return "".join("+" if nibbles[n // 4] >> (n % 4) & 1 else "-" for n in range(SIZE))


def normalize(scope: str) -> str:
    """A scope string cut or padded (with '+') to 59 characters; anything but '+' counts as '-'."""
    return "".join("+" if c == "+" else "-" for c in scope[:SIZE]).ljust(SIZE, "+")


# ---- which leaves does an item cover? (assumed)
_STRIP = re.compile(r"/(?:ch/(\d\d)|rtn/(aux|\d)|bus/(\d)|fxsend/(\d)|lr)/(.*)")
_SEND = re.compile(r"mix/(\d\d)/")


def _strip_index(m: re.Match) -> int:
    ch, rtn, bus, fxs = m.group(1), m.group(2), m.group(3), m.group(4)
    if ch:
        return int(ch) - 1
    if rtn:
        return 16 if rtn == "aux" else 16 + int(rtn)
    if bus:
        return 21 + int(bus) - 1
    if fxs:
        return 27 + int(fxs) - 1
    return 31                                                           # /lr


def _group(rest: str) -> int:
    """The parameter-selection item of a leaf below a strip (measured)."""
    if rest.startswith(("config/insrc", "config/rtnsrc")):
        return _IDX["Source"]
    if rest.startswith(("preamp/", "insert/")):                         # preamp incl. rtnsw, insert on/sel
        return _IDX["Input"]
    if rest.startswith(("eq/", "geq/")):
        return _IDX["EQ"]
    if rest.startswith(("dyn/", "gate/")):
        return _IDX["Dyn"]
    m = _SEND.match(rest)
    if m:
        return _IDX["Send1"] + int(m.group(1)) - 1
    if rest in ("mix/fader", "mix/pan"):
        return _IDX["Fader/Pan"]
    if rest in ("mix/on", "mix/lr"):
        return _IDX["Mute"]                                             # mute and the main assignment
    return _IDX["Config"]                                               # name, colour, automix, grp/dca, grp/mute


def items_of(path: str) -> list[int]:
    """Indices of the scope items that must ALL be included for a recall to touch `path`; empty = never recalled."""
    m = _STRIP.fullmatch(path)
    if m:
        return [_strip_index(m), _group(m.group(5))]
    m = re.fullmatch(r"/dca/(\d)/.*", path)
    if m:
        return [_IDX["Dca1"] + int(m.group(1)) - 1]
    m = re.fullmatch(r"/fx/(\d)/.*", path)
    if m:
        return [_IDX["FxSlot1"] + int(m.group(1)) - 1]
    m = re.fullmatch(r"/headamp/(\d\d)/.*", path)
    if m:
        n = min(int(m.group(1)), 17)
        return [n - 1, _IDX["Source" if n == 17 else "Input"]]          # the aux input follows Source, the preamps Input
    if path.startswith("/routing/"):
        return [_IDX["In/Out"]]
    if path.startswith("/config/"):
        return [_IDX["GlobalConfig"]]
    return []                                                           # /-prefs, /-stat, /-snap*, /-insert ...


def covers(scope: str, path: str) -> bool:
    items = items_of(path)
    return bool(items) and all(scope[i] == "+" for i in items)
