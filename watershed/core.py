"""Core model for the Watershed Protocol simulation.

Simulation only -- this is a discrete-tick model of a data catchment, not a
hydrology model and not a network protocol implementation.

Topology (fixed)::

    4 headwater sources
      -> 4 tributaries (each optionally: dam, then floodplain)
      -> 2 pair confluences (tributaries 0+1, 2+3)
      -> 1 main-stem confluence
      -> outlet

Every edge has a travel delay of one tick, so an event that is never held
back takes exactly 4 ticks from generation to outlet.

Water is carried in :class:`Parcel` objects.  A parcel has a ``volume``, a
``count`` (how many original events it represents -- metadata preserved by
aggregation and split proportionally when a parcel is divided) and a
``birth`` tick (volume-weighted when parcels merge, so latency accounting
stays honest after aggregation).

Overflow is never silently dropped: when a dam or floodplain exceeds its
capacity the excess volume is returned to the caller as *spilled* and is
counted in the run metrics.  Spilled volume does not reach the outlet.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

POLICIES = ("direct", "watershed", "dam_only", "floodplain_only", "agg_only")
SCENARIOS = ("steady", "storm", "staggered_storms", "drought", "prolonged_rain")

# Catchment shape / tuning constants.  Volumes are in abstract "event
# volume" units; a typical event has volume ~1.
NUM_TRIBUTARIES = 4
EDGE_DELAY = 1  # ticks per edge; 4 edges source -> outlet

DAM_CAPACITY = 180.0
DAM_MAX_RELEASE = 6.0  # volume per tick per tributary

FLOODPLAIN_CAPACITY = 150.0
FLOODPLAIN_PASS_THROUGH = 3.0  # inflow volume per tick passed straight on
FLOODPLAIN_RETURN_RATE = 2.0  # max stored volume returned per tick

_EPS = 1e-12

__all__ = [
    "POLICIES",
    "SCENARIOS",
    "NUM_TRIBUTARIES",
    "EDGE_DELAY",
    "DAM_CAPACITY",
    "DAM_MAX_RELEASE",
    "FLOODPLAIN_CAPACITY",
    "FLOODPLAIN_PASS_THROUGH",
    "FLOODPLAIN_RETURN_RATE",
    "Parcel",
    "Dam",
    "Floodplain",
    "aggregate",
    "policy_features",
]


@dataclass
class Parcel:
    """A volume of water travelling together.

    ``count`` is the number of original events represented (float because a
    split parcel carries a proportional share).  ``birth`` is the
    volume-weighted generation tick of the water in the parcel.
    """

    volume: float
    count: float
    birth: float


def policy_features(policy: str) -> tuple[bool, bool, bool]:
    """Return ``(use_dams, use_floodplains, use_aggregation)`` for a policy."""
    return {
        "direct": (False, False, False),
        "watershed": (True, True, True),
        "dam_only": (True, False, False),
        "floodplain_only": (False, True, False),
        "agg_only": (False, False, True),
    }[policy]


def _take(queue: "deque[Parcel]", budget: float) -> list[Parcel]:
    """Pop up to ``budget`` volume from the front of ``queue`` (FIFO).

    Splits the head parcel if only part of it fits in the budget; the
    remainder stays queued with its count reduced proportionally.
    """
    out: list[Parcel] = []
    while queue and budget > _EPS:
        head = queue[0]
        if head.volume <= budget + _EPS:
            out.append(queue.popleft())
            budget -= head.volume
        else:
            share = budget / head.volume
            out.append(Parcel(volume=budget, count=head.count * share,
                              birth=head.birth))
            head.volume -= budget
            head.count -= head.count * share
            budget = 0.0
    return out


def _spill_excess(queue: "deque[Parcel]", capacity: float,
                  stored: float) -> float:
    """Remove volume above ``capacity`` from the tail; return spilled volume.

    The newest water spills first (it arrived at a full reservoir), so older
    queued water keeps its place.  ``stored`` is the caller's cached queue
    volume, so this stays O(spilled parcels), not O(queue).
    """
    excess = stored - capacity
    spilled = 0.0
    while excess > _EPS and queue:
        tail = queue[-1]
        if tail.volume <= excess + _EPS:
            spilled += tail.volume
            excess -= tail.volume
            queue.pop()
        else:
            share = excess / tail.volume
            tail.count -= tail.count * share
            tail.volume -= excess
            spilled += excess
            excess = 0.0
    return spilled


class Dam:
    """Holds back floods: finite capacity, capped release per tick.

    Water arriving at a full dam spills (counted by the caller).  Release is
    FIFO up to ``max_release`` volume per tick, so a burst is metered out
    over many ticks at the cost of latency -- and of spill if the burst is
    bigger than the reservoir.
    """

    def __init__(self, capacity: float = DAM_CAPACITY,
                 max_release: float = DAM_MAX_RELEASE) -> None:
        self.capacity = capacity
        self.max_release = max_release
        self.queue: deque[Parcel] = deque()
        self._stored = 0.0
        self.peak_fill_fraction = 0.0

    @property
    def stored_volume(self) -> float:
        return self._stored

    def receive(self, parcels: list[Parcel]) -> float:
        """Add arriving parcels; return spilled volume (0 if none)."""
        self.queue.extend(parcels)
        self._stored += sum(p.volume for p in parcels)
        spilled = _spill_excess(self.queue, self.capacity, self._stored)
        self._stored -= spilled
        if self.capacity > 0:
            fill = min(1.0, self._stored / self.capacity)
            self.peak_fill_fraction = max(self.peak_fill_fraction, fill)
        return spilled

    def release(self) -> list[Parcel]:
        """Release up to ``max_release`` volume, FIFO."""
        released = _take(self.queue, self.max_release)
        self._stored -= sum(p.volume for p in released)
        return released


class Floodplain:
    """Absorbs bursts and returns the water slowly.

    Inflow up to ``pass_through`` volume per tick flows straight on; the
    excess is absorbed up to ``capacity`` (overflow spills, counted by the
    caller).  On ticks where inflow is below the pass-through rate, stored
    water returns at up to ``return_rate`` volume per tick, and total
    outflow never exceeds the pass-through rate -- so the floodplain caps
    the downstream peak but stretches the tail, adding latency.
    """

    def __init__(self, capacity: float = FLOODPLAIN_CAPACITY,
                 pass_through: float = FLOODPLAIN_PASS_THROUGH,
                 return_rate: float = FLOODPLAIN_RETURN_RATE) -> None:
        self.capacity = capacity
        self.pass_through = pass_through
        self.return_rate = return_rate
        self.queue: deque[Parcel] = deque()
        self._stored = 0.0
        self.peak_use_fraction = 0.0

    @property
    def stored_volume(self) -> float:
        return self._stored

    def process(self, parcels: list[Parcel]) -> tuple[list[Parcel], float]:
        """Process one tick of inflow; return ``(outflow, spilled_volume)``."""
        inflow_volume = sum(p.volume for p in parcels)
        queue: deque[Parcel] = deque(parcels)
        outflow = _take(queue, self.pass_through)
        # Whatever did not pass through is absorbed (or spills).
        self.queue.extend(queue)
        self._stored += inflow_volume - sum(p.volume for p in outflow)
        spilled = _spill_excess(self.queue, self.capacity, self._stored)
        self._stored -= spilled
        if self.capacity > 0:
            use = min(1.0, self._stored / self.capacity)
            self.peak_use_fraction = max(self.peak_use_fraction, use)
        if inflow_volume < self.pass_through - _EPS:
            headroom = self.pass_through - inflow_volume
            returned = _take(self.queue, min(self.return_rate, headroom))
            self._stored -= sum(p.volume for p in returned)
            outflow.extend(returned)
        return outflow, spilled


def aggregate(parcels: list[Parcel]) -> tuple[list[Parcel], int]:
    """Merge parcels arriving at a confluence in the same tick into one.

    Total volume and event-count metadata are preserved exactly; the merged
    parcel's birth tick is the volume-weighted average, so downstream
    latency figures reflect the age of the water, not the merge time.
    Returns ``(parcels_out, merged_away)`` where ``merged_away`` is how many
    parcels disappeared into the aggregate.
    """
    if len(parcels) <= 1:
        return list(parcels), 0
    volume = sum(p.volume for p in parcels)
    count = sum(p.count for p in parcels)
    birth = (sum(p.birth * p.volume for p in parcels) / volume
             if volume > _EPS else parcels[0].birth)
    return [Parcel(volume=volume, count=count, birth=birth)], len(parcels) - 1
