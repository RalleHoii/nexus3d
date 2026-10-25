"""A resource's history (ADR 0030): availability over a day, a week and a month, its
statuses over the last day, and its load in five-minute steps."""

import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from nexus3d.api import scope as area
from nexus3d.api.context import ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import UserDep
from nexus3d.domain import Status
from nexus3d.history.queries import availability, load_series, spans
from nexus3d.inventory.models import ResourceRow

router = APIRouter(tags=["inventory"], responses=PROBLEM_RESPONSES)

MAX_SPANS = 200
"""Parts of the day's strip at most (a flapping day is merged to this)."""


class Availability(BaseModel):
    """Share of the known, not simulated time up (healthy or degraded); None without
    any known time in the window."""

    day: float | None
    week: float | None
    month: float | None


class SpanView(BaseModel):
    start: datetime
    end: datetime
    status: Status
    simulated: bool


class LoadPointView(BaseModel):
    at: datetime
    """Start of the five-minute step."""
    cpu: float | None
    cpus: int | None
    memory: float | None
    memory_limit: float | None


class HistoryView(BaseModel):
    resource_id: uuid.UUID
    availability: Availability
    day: list[SpanView]
    """Statuses over the last 24 hours."""
    load: list[LoadPointView]
    """Load over the last 24 hours, where a source reports it."""


@router.get("/resources/{resource_id}/history", operation_id="getResourceHistory")
def get_history(
    resource_id: uuid.UUID, session: SessionDep, context: ContextDep, user: UserDep
) -> HistoryView:
    row = session.get(ResourceRow, resource_id)
    visible = area.visible_ids(session, user)
    if row is None or row.removed_at is not None or (visible is not None and row.id not in visible):
        raise HTTPException(404, "No such resource")
    now = context.clock.now()
    day = spans(session, row.id, now - timedelta(days=1), now)
    return HistoryView(
        resource_id=row.id,
        availability=Availability(
            day=availability(day),
            week=availability(spans(session, row.id, now - timedelta(days=7), now)),
            month=availability(spans(session, row.id, now - timedelta(days=30), now)),
        ),
        day=[
            SpanView(start=s.start, end=s.end, status=s.status, simulated=s.simulated) for s in day
        ],
        load=[
            LoadPointView(
                at=p.at, cpu=p.cpu, cpus=p.cpus, memory=p.memory, memory_limit=p.memory_limit
            )
            for p in load_series(session, row.id, now - timedelta(days=1))
        ],
    )
