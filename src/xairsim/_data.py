"""Access to the data files shipped inside the package (src/xairsim/data/)."""
from __future__ import annotations

from importlib import resources
from pathlib import Path

CATALOG = "xr18-catalog.yaml"      # the built parameter catalog
NODES = "nodes.yaml"               # argument layout of node queries (/ch/01/config ...)
METERS = "meters.yaml"             # meter blob layout
MODELS = "models.yaml"             # the consoles of the family (see models.py)
FACTORY = "factory.yaml"           # rules applied on top of the catalog defaults


def read_text(name: str, path: Path | str | None = None) -> str:
    """Text of the packaged data file `name`, or of `path` when given (tests, custom catalogs)."""
    if path is not None:
        return Path(path).read_text()
    return (resources.files("xairsim") / "data" / name).read_text(encoding="utf-8")


def data_path(name: str = CATALOG) -> Path:
    """Filesystem path of a packaged data file (regular installs and editable installs)."""
    return Path(str(resources.files("xairsim") / "data" / name))
