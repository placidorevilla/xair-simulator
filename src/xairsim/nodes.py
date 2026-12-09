"""Node queries: a bare group path (e.g. /ch/01/config) answers with all its values in one message.

The layout (argument order and types) comes from data/nodes.yaml; values come from the State.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import _data
from .templates import expand


@dataclass(frozen=True)
class Node:
    path: str
    leaves: tuple[str, ...]       # state keys, one per argument ('<node>/_N' for opaque values)
    tags: str                     # one OSC tag per argument; 'x' = take the stored value's own type
    conf: str

    def values(self, state) -> list:
        out = []
        tags = self.tags
        if tags == "fx":                 # /fx/N/par: argument types depend on the slot's effect type
            tags = state.fx_tags(int(self.path[4])).replace("-", "f")
        for key, tag in zip(self.leaves, tags):
            v = state.values.get(key)
            if v is None:
                v = state.opaque.get(key, "" if tag == "s" else 0.0 if tag == "f" else 0)
            if tag == "f":
                v = float(v)
            elif tag == "i":
                v = int(v) if not isinstance(v, float) or not math.isnan(v) else 0
            out.append(v)
        return out


class Nodes:
    def __init__(self, entries: list[dict]):
        self.by_path: dict[str, Node] = {}
        for e in entries:
            for tmpl in ([e["node"]] if isinstance(e["node"], str) else e["node"]):
                for path in expand(tmpl):
                    self.by_path[path] = self._build(path, e)

    @staticmethod
    def _build(path: str, e: dict) -> Node:
        tags = e["tags"]
        if "array" in e:
            a = e["array"]
            if "names" in a:                  # leaves named by label (GEQ: 20, 31.5, 1k ...)
                leaves = tuple(f"{path}/{n}" for n in a["names"])
            else:
                leaves = tuple(f"{path}/{str(a['start'] + i).zfill(a['width'])}" for i in range(a["count"]))
            if tags.endswith("*"):
                tags = tags[0] * len(leaves)
        else:
            leaves = tuple(f"{path}/_{i}" if n == "_" else f"{path}/{n}" for i, n in enumerate(e["args"]))
        return Node(path, leaves, tags, e["conf"])

    @classmethod
    def load(cls, path: Path | str | None = None) -> "Nodes":
        """The node layouts are the same on every model."""
        return cls(yaml.safe_load(_data.read_text(_data.NODES, path)))

    def get(self, path: str) -> Node | None:
        return self.by_path.get(path)

    def parent_of(self, leaf: str) -> Node | None:
        return self.by_path.get(leaf.rpartition("/")[0])
