"""Status evaluation: stale observations are never reported as current."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from nexus3d.domain import Status

# Worst first. Unknown ranks above healthy: we never claim "healthy" while any
# signal is unknown.
_SEVERITY = {Status.DOWN: 3, Status.DEGRADED: 2, Status.UNKNOWN: 1, Status.HEALTHY: 0}


@dataclass(frozen=True, slots=True)
class EffectiveSignal:
    status: Status
    """What we report now: ``unknown`` if the observation is stale."""
    reported_status: Status
    """What the source last reported."""
    stale: bool


def evaluate_signal(
    reported: Status, observed_at: datetime, ttl_seconds: int, now: datetime
) -> EffectiveSignal:
    stale = now - observed_at > timedelta(seconds=ttl_seconds)
    return EffectiveSignal(
        status=Status.UNKNOWN if stale else reported, reported_status=reported, stale=stale
    )


def overall_status(statuses: Iterable[Status]) -> Status:
    """Worst of the given statuses; ``unknown`` if there are none."""
    return max(statuses, key=_SEVERITY.__getitem__, default=Status.UNKNOWN)
