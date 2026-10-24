"""What resources use right now, where a source reports it (ADR 0018): CPU and memory
of containers read through an agent, and the demo's. Kept in memory only."""

import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from nexus3d.api import scope as area
from nexus3d.api.context import ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import UserDep
from nexus3d.inventory.models import ResourceRow, SourceRow

router = APIRouter(tags=["inventory"], responses=PROBLEM_RESPONSES)

MAX_AGE = timedelta(minutes=3)
"""Older readings are not shown (a source that stopped answering)."""


class LoadView(BaseModel):
    resource_id: uuid.UUID
    at: datetime
    cpu: float | None
    """CPU cores in use (1.0: one core fully busy)."""
    cpus: int | None
    """Cores the resource may use."""
    memory: int | None
    """Bytes in use."""
    memory_limit: int | None


class LoadsView(BaseModel):
    items: list[LoadView]


@router.get("/load", operation_id="getLoad")
def get_load(session: SessionDep, context: ContextDep, user: UserDep) -> LoadsView:
    """The latest load of the resources in the user's area that have one."""
    readings = context.load()
    if not readings:
        return LoadsView(items=[])
    oldest = context.clock.now() - MAX_AGE
    visible = area.visible_ids(session, user)
    rows = session.execute(
        select(SourceRow.name, ResourceRow.external_id, ResourceRow.id)
        .join(SourceRow, SourceRow.id == ResourceRow.source_id)
        .where(ResourceRow.removed_at.is_(None))
    )
    items = []
    for source, external_id, rid in rows:
        load = readings.get((source, external_id))
        if load is None or load.at < oldest or (visible is not None and rid not in visible):
            continue
        items.append(
            LoadView(
                resource_id=rid,
                at=load.at,
                cpu=load.cpu,
                cpus=load.cpus,
                memory=load.memory,
                memory_limit=load.memory_limit,
            )
        )
    return LoadsView(items=items)
