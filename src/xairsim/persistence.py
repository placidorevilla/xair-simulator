"""Save / load the console state (values + snapshot library) as one JSON file.

The real mixer keeps its state in flash (`/-action/savestate`, and on power-off). The simulator does the same:
it loads the state file at start (if present) and writes it on `/-action/savestate`, on SIGUSR1, after changes
(`--save-after`, `--save-every`) and when it shuts down. The file is written atomically. Unknown paths and values
of the wrong type are dropped on load, so an old state file survives catalog changes.

Default location (`default_state_path`): `$XDG_STATE_HOME/xairsim/state-<model>.json` (`~/.local/state` if unset) on Linux and
other Unix systems, `~/Library/Application Support/xairsim/state-<model>.json` on macOS, `%LOCALAPPDATA%\\xairsim\\state-<model>.json`
on Windows, with the model in lower case (`state-xr18.json`, `state-xr12.json`, ...): every console follows the same pattern.
"""
from __future__ import annotations

import json
import logging
import os
import posixpath
import sys
import tempfile
from pathlib import Path

from .state import SCOPE_ALL, State, same

log = logging.getLogger("xairsim")
VERSION = 1
APP_DIR = "xairsim"


def default_state_path(model: str, env=None, platform: str | None = None, home: str | os.PathLike | None = None) -> Path:
    """Where the state of `model` lives when no `--state FILE` is given (the other arguments exist for tests).
    Every model has its own `state-<model>.json`, so switching models never mixes states."""
    env = os.environ if env is None else env
    platform = platform or sys.platform
    home = Path(home) if home else Path.home()
    if platform == "win32":
        base = Path(env.get("LOCALAPPDATA") or env.get("APPDATA") or home / "AppData" / "Local")
    else:
        xdg = env.get("XDG_STATE_HOME", "")
        if xdg and posixpath.isabs(xdg):                  # the XDG spec: relative values are invalid, ignore them (POSIX rules, whatever the host)
            base = Path(xdg)
        elif platform == "darwin":
            base = home / "Library" / "Application Support"
        else:
            base = home / ".local" / "state"
    return base / APP_DIR / f"state-{model.lower()}.json"


def dump(state: State) -> dict:
    return {
        "version": VERSION,
        "name": state.name,
        "values": state.values,
        "snapshots": {str(n): s for n, s in state.snapshots.items()},
    }


def _compatible(current, saved) -> bool:
    if isinstance(current, str):
        return isinstance(saved, str)
    if isinstance(current, bool) or isinstance(saved, bool):
        return False
    if isinstance(current, int):
        return isinstance(saved, int)
    return isinstance(saved, (int, float))             # floats (NaN included)


def load(state: State, data: dict) -> int:
    """Apply a dump to `state`; returns the number of values restored."""
    if data.get("version") != VERSION:
        raise ValueError(f"unsupported state file version {data.get('version')!r}")
    n = 0
    for path, v in data["values"].items():
        if state.catalog.model.usb_host and path.startswith(("/-stat/tape/", "/-stat/usb")):
            continue                          # the simulated stick is not state: it is put in afresh at every start
        if path in state.values and _compatible(state.values[path], v):
            state.values[path] = float(v) if isinstance(state.values[path], float) else v
            n += 1
    state.name = state.values.get("/-prefs/name", state.name)
    for k, s in data.get("snapshots", {}).items():
        vals = {p: v for p, v in s["values"].items() if p in state.values and _compatible(state.values[p], v)}
        state.snapshots[int(k)] = {"values": vals, "name": s["name"], "scope": s.get("scope", SCOPE_ALL)}
    return n


def save_file(state: State, path: str | os.PathLike) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(dump(state), f, separators=(",", ":"))
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise
    log.info("state saved to %s", path)


def load_file(state: State, path: str | os.PathLike) -> int:
    path = Path(path)
    if not path.exists():
        return 0
    return load(state, json.loads(path.read_text()))


def reload_file(state: State, path: str | os.PathLike) -> list[str]:
    """Re-read `path` and apply it over the running state (SIGHUP). Snapshots are replaced by the file's library.
    Returns the paths whose value changed; the state is left untouched if the file cannot be read."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(path)
    data = json.loads(path.read_text())
    old_values, old_snaps, old_name = dict(state.values), dict(state.snapshots), state.name
    try:
        state.snapshots.clear()
        load(state, data)
    except BaseException:
        state.values.clear(); state.values.update(old_values)
        state.snapshots.clear(); state.snapshots.update(old_snaps)
        state.name = old_name
        raise
    return [p for p, v in state.values.items() if not same(old_values.get(p), v)]


def quarantine(path: str | os.PathLike) -> Path:
    """Move an unreadable state file out of the way (so the next save does not destroy it); returns the new name."""
    path = Path(path)
    target = path.with_name(path.name + ".corrupt")
    os.replace(path, target)
    return target
