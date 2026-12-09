"""Factory state of the console (what /-action/initall restores). Rules: data/factory.yaml."""
from __future__ import annotations

from fnmatch import fnmatchcase
from pathlib import Path

import yaml

from . import _data
from .fx import FxTypes


def load_rules(path: Path | str | None = None) -> dict:
    return yaml.safe_load(_data.read_text(_data.FACTORY, path))


def compute(base: dict, rules: dict, fx: FxTypes | None = None, old: dict | None = None) -> dict:
    """base: path -> default value of the catalog (the factory values read from a real console).
    old: the live values when resetting a running console (only the `keep` prefixes are taken from it).
    fx is unused (the defaults already hold consistent FX types and parameters) and kept for callers.
    Returns path -> factory value."""
    values = dict(base)
    if old:
        for path in values:
            if path in old and path.startswith(tuple(rules["keep"])):
                values[path] = old[path]
    for rule in rules.get("set", []):
        for path in values:
            if any(fnmatchcase(path, g) for g in rule["match"]):
                values[path] = rule["value"]
    return values
