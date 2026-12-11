"""Behringer X-Air / Midas MR (XR12, XR16, XR18, X18, MR12, MR18) OSC simulator and parameter catalog.

Library use::

    from xairsim import Catalog, State
    catalog = Catalog.load()          # the catalog shipped with the package
    state = State(catalog, "My console")

Run the simulator with the ``xairsim`` command (see ``xairsim --help``).
"""
from ._data import data_path
from .catalog import Catalog, Param
from .state import State

__version__ = "0.1.2"
__all__ = ["Catalog", "Param", "State", "data_path", "__version__"]
