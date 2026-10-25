"""Availability, the status strip and load over time (ADR 0030)."""

import math
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus3d.domain import Load, Status
from nexus3d.history.models import LoadSampleRow, StatusChangeRow

STEP = timedelta(minutes=5)
"""Load is kept in steps of five minutes."""
UP = frozenset({Status.HEALTHY, Status.DEGRADED})
"""Degraded still answers: it counts as available, as uptime monitors count it."""


@dataclass(frozen=True, slots=True)
class Span:
    start: datetime
    end: datetime
    status: Status
    simulated: bool


def spans(session: Session, resource_id: uuid.UUID, since: datetime, now: datetime) -> list[Span]:
    """The resource's statuses from ``since`` to ``now``; before its first known status
    nothing is returned for that time."""
    before = session.scalars(
        select(StatusChangeRow)
        .where(StatusChangeRow.resource_id == resource_id, StatusChangeRow.at < since)
        .order_by(StatusChangeRow.at.desc())
        .limit(1)
    ).first()
    rows = list(
        session.scalars(
            select(StatusChangeRow)
            .where(
                StatusChangeRow.resource_id == resource_id,
                StatusChangeRow.at >= since,
                StatusChangeRow.at <= now,
            )
            .order_by(StatusChangeRow.at, StatusChangeRow.id)
        )
    )
    changes = ([before] if before is not None else []) + rows
    out: list[Span] = []
    for i, row in enumerate(changes):
        start = max(row.at, since)
        end = changes[i + 1].at if i + 1 < len(changes) else now
        if end > start:
            out.append(Span(start, end, row.status, row.simulated))
    return out


def availability(found: list[Span]) -> float | None:
    """The share of known, not simulated time the resource was up; None without any."""
    up = down = 0.0
    for span in found:
        if span.simulated or span.status is Status.UNKNOWN:
            continue
        seconds = (span.end - span.start).total_seconds()
        if span.status in UP:
            up += seconds
        else:
            down += seconds
    return up / (up + down) if up + down > 0 else None


def bucket_of(at: datetime) -> datetime:
    seconds = int(at.timestamp()) // int(STEP.total_seconds()) * int(STEP.total_seconds())
    return datetime.fromtimestamp(seconds, UTC)


def record_load(
    session: Session,
    readings: Mapping[uuid.UUID, Load],
    recorded: dict[uuid.UUID, datetime],
) -> None:
    """Add readings not recorded yet to their five-minute step (``recorded``: the time
    of the last reading added per resource, kept by the caller)."""
    for rid, load in readings.items():
        if recorded.get(rid) is not None and load.at <= recorded[rid]:
            continue
        recorded[rid] = load.at
        bucket = bucket_of(load.at)
        row = session.get(LoadSampleRow, (rid, bucket))
        if row is None:
            row = LoadSampleRow(
                resource_id=rid,
                bucket=bucket,
                cpu_sum=0.0,
                cpu_count=0,
                memory_sum=0.0,
                memory_count=0,
            )
            session.add(row)
        if load.cpu is not None and math.isfinite(load.cpu):
            row.cpu_sum += load.cpu
            row.cpu_count += 1
        if load.memory is not None:
            row.memory_sum += float(load.memory)
            row.memory_count += 1
        row.cpus = load.cpus
        row.memory_limit = float(load.memory_limit) if load.memory_limit is not None else None


@dataclass(frozen=True, slots=True)
class LoadPoint:
    at: datetime
    cpu: float | None
    cpus: int | None
    memory: float | None
    memory_limit: float | None


def load_series(session: Session, resource_id: uuid.UUID, since: datetime) -> list[LoadPoint]:
    rows = session.scalars(
        select(LoadSampleRow)
        .where(LoadSampleRow.resource_id == resource_id, LoadSampleRow.bucket >= since)
        .order_by(LoadSampleRow.bucket)
    )
    return [
        LoadPoint(
            at=r.bucket,
            cpu=r.cpu_sum / r.cpu_count if r.cpu_count else None,
            cpus=r.cpus,
            memory=r.memory_sum / r.memory_count if r.memory_count else None,
            memory_limit=r.memory_limit,
        )
        for r in rows
    ]
