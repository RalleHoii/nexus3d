from datetime import UTC, datetime, timedelta

from nexus3d.domain import Status
from nexus3d.inventory.status import evaluate_signal, overall_status

START = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def test_fresh_observation_keeps_reported_status() -> None:
    result = evaluate_signal(
        Status.HEALTHY, START, ttl_seconds=60, now=START + timedelta(seconds=60)
    )

    assert result.status == Status.HEALTHY
    assert not result.stale


def test_stale_observation_is_reported_as_unknown() -> None:
    result = evaluate_signal(
        Status.HEALTHY, START, ttl_seconds=60, now=START + timedelta(seconds=61)
    )

    assert result.status == Status.UNKNOWN
    assert result.reported_status == Status.HEALTHY
    assert result.stale


def test_overall_status_is_the_worst() -> None:
    assert overall_status([Status.HEALTHY, Status.DEGRADED]) == Status.DEGRADED
    assert overall_status([Status.DEGRADED, Status.DOWN, Status.UNKNOWN]) == Status.DOWN


def test_unknown_outranks_healthy() -> None:
    assert overall_status([Status.HEALTHY, Status.UNKNOWN]) == Status.UNKNOWN


def test_no_signals_means_unknown() -> None:
    assert overall_status([]) == Status.UNKNOWN
