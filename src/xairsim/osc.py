"""Minimal OSC 1.0 codec: messages and bundles, argument types i f s b (plus T F N)."""
from __future__ import annotations

import struct
from dataclasses import dataclass, field


@dataclass
class Message:
    address: str
    args: list = field(default_factory=list)
    tags: str = ""          # type tags without the leading comma

    def __repr__(self) -> str:
        return f"{self.address} ,{self.tags} {self.args}"


def _pad(data: bytes) -> bytes:
    return data + b"\0" * (4 - len(data) % 4)   # always >= 1 NUL, aligned to 4


def encode(address: str, *args) -> bytes:
    """Encode a message. Python types map to tags: int->i, float->f, str->s, bytes->b."""
    tags, body = "", b""
    for a in args:
        if isinstance(a, bool):
            tags += "T" if a else "F"
        elif isinstance(a, int):
            tags, body = tags + "i", body + struct.pack(">i", a)
        elif isinstance(a, float):
            tags, body = tags + "f", body + struct.pack(">f", a)
        elif isinstance(a, str):
            tags, body = tags + "s", body + _pad(a.encode())
        elif isinstance(a, (bytes, bytearray)):
            pad = (-len(a)) % 4
            tags, body = tags + "b", body + struct.pack(">i", len(a)) + bytes(a) + b"\0" * pad
        else:
            raise TypeError(f"unsupported OSC argument {a!r}")
    return _pad(address.encode()) + _pad(b"," + tags.encode()) + body


def _read_str(data: bytes, pos: int) -> tuple[str, int]:
    end = data.find(b"\0", pos)
    if end < 0:                               # unpadded packet (X-Air Edit discovery sends bare "/xinfo")
        return data[pos:].decode(errors="replace"), len(data)
    return data[pos:end].decode(errors="replace"), (end + 4) & ~3


def decode_message(data: bytes) -> Message:
    address, pos = _read_str(data, 0)
    if pos >= len(data):                      # OSC 1.0 allows a missing type tag string
        return Message(address)
    tagstr, pos = _read_str(data, pos)
    tags, args = tagstr.lstrip(","), []
    for t in tags:
        if t == "i":
            args.append(struct.unpack_from(">i", data, pos)[0]); pos += 4
        elif t == "f":
            args.append(struct.unpack_from(">f", data, pos)[0]); pos += 4
        elif t == "s":
            s, pos = _read_str(data, pos); args.append(s)
        elif t == "b":
            n = struct.unpack_from(">i", data, pos)[0]; pos += 4
            args.append(bytes(data[pos:pos + n])); pos += (n + 3) & ~3
        elif t in "TFN":
            args.append({"T": True, "F": False, "N": None}[t])
        else:
            raise ValueError(f"unsupported type tag {t!r} in {address}")
    return Message(address, args, tags)


def decode(data: bytes) -> list[Message]:
    """Decode a packet (message or bundle, nested bundles flattened)."""
    if not data.startswith(b"#bundle\0"):
        return [decode_message(data)]
    out, pos = [], 16                          # skip header + 8-byte timetag
    while pos < len(data):
        size = struct.unpack_from(">i", data, pos)[0]; pos += 4
        out += decode(data[pos:pos + size]); pos += size
    return out
