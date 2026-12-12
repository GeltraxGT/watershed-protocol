"""Watershed Protocol -- a data-catchment simulation (stdlib only).

Public API (binding for Slice B)::

    from watershed import POLICIES, SCENARIOS, run_scenario
    # equivalently: from watershed.sim import POLICIES, SCENARIOS, run_scenario
"""

from .core import POLICIES, SCENARIOS, Dam, Floodplain, Parcel, aggregate
from .sim import run_scenario

__all__ = [
    "POLICIES",
    "SCENARIOS",
    "run_scenario",
    "Dam",
    "Floodplain",
    "Parcel",
    "aggregate",
]
