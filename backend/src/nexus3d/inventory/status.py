"""Status evaluation: stale observations are never reported as current."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from nexus3d.domain import ResourceType, Status

# Worst first. Unknown ranks above healthy: we never claim "healthy" while any
# signal is unknown; nor while a check is not run because its target is refused.
_SEVERITY = {
    Status.DOWN: 4,
    Status.DEGRADED: 3,
    Status.UNKNOWN: 2,
    Status.MISCONFIGURED: 1,
    Status.HEALTHY: 0,
    Status.NONE: -1,
}

STATUSLESS = frozenset({ResourceType.NETWORK})
"""Types that have no status by nature: without a signal they are "none", not "unknown"
(a Docker network; homelab feedback: 19 of them counted as unknown)."""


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


def overall_status(statuses: Iterable[Status], kind: ResourceType | None = None) -> Status:
    """Worst of the given statuses; without any, ``none`` for a type that has no status
    (``kind`` in STATUSLESS), else ``unknown``."""
    default = Status.NONE if kind in STATUSLESS else Status.UNKNOWN
    return max(statuses, key=_SEVERITY.__getitem__, default=default)
