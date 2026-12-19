import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from nexus3d.api import scope
from nexus3d.api.context import ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import UserDep
from nexus3d.domain import ResourceType, Status
from nexus3d.inventory import queries
from nexus3d.inventory.models import SourceRow
from nexus3d.inventory.views import (
    RelationView,
    ResourceDetailView,
    ResourceView,
    SourceView,
    TopologyView,
)
from nexus3d.preferences import store

router = APIRouter(tags=["inventory"], responses=PROBLEM_RESPONSES)

Limit = Annotated[int, Query(ge=1, le=500)]
Cursor = Annotated[
    uuid.UUID | None, Query(description="Opaque cursor from a previous page's `next_cursor`.")
]


class ResourcePage(BaseModel):
    items: list[ResourceView]
    next_cursor: str | None


class RelationPage(BaseModel):
    items: list[RelationView]
    next_cursor: str | None


@router.get("/sources", operation_id="listSources")
def list_sources(session: SessionDep, context: ContextDep, user: UserDep) -> list[SourceView]:
    """Sources in effect; for a user with a scope, those with a resource in it."""
    console = {s.name for s in store.load(session).sources}
    visible = scope.visible_ids(session, user)
    shown = scope.visible_sources(session, visible)
    counts = queries.resource_counts(session, visible)
    files = {s.name for s in context.pinned.file_sources}

    def managed(name: str) -> Literal["console", "file", "server"]:
        if name in files:
            return "file"  # nexus.yaml wins over a console source of the same name
        return "console" if name in console else "server"

    return [
        s.model_copy(
            update={"managed_by": managed(s.name), "resource_count": counts.get(s.name, 0)}
        )
        for s in queries.list_sources(session, context.live.capabilities)
        if shown is None or s.name in shown
    ]


@router.get("/resources", operation_id="listResources")
def list_resources(
    session: SessionDep,
    context: ContextDep,
    user: UserDep,
    type: Annotated[list[ResourceType], Query()] = [],  # noqa: B006 (FastAPI copies defaults)
    status: Annotated[list[Status], Query()] = [],  # noqa: B006
    zone: str | None = None,
    cursor: Cursor = None,
    limit: Limit = 100,
) -> ResourcePage:
    page = queries.list_resources(
        session,
        context.clock.now(),
        types=type,
        statuses=status,
        zone=zone,
        zones=user.zones,
        cursor=cursor,
        limit=limit,
    )
    return ResourcePage(items=page.items, next_cursor=page.next_cursor)


@router.get("/resources/{resource_id}", operation_id="getResource")
def get_resource(
    resource_id: uuid.UUID, session: SessionDep, context: ContextDep, user: UserDep
) -> ResourceDetailView:
    """Relations to resources outside the user's area name neither the resource nor its
    id (the nil UUID stands in)."""
    resource = queries.get_resource(session, resource_id, context.clock.now())
    if resource is None:
        raise HTTPException(404, "Resource not found")
    return scope.resource(resource, scope.visible_ids(session, user))


class CheckView(BaseModel):
    at: datetime
    signal: str
    status: Status
    detail: str | None
    milliseconds: int
    retried: bool = Field(description="Tried a second time a few seconds after a failure.")


@router.get("/resources/{resource_id}/checks", operation_id="getResourceChecks")
def get_resource_checks(
    resource_id: uuid.UUID, session: SessionDep, context: ContextDep, user: UserDep
) -> list[CheckView]:
    """The last checks of a resource (websites, DNS, certificates, checks by hand),
    newest first, with how long they took and why they failed; kept in memory only, so
    empty after a restart and for what is not checked by Nexus3d itself."""
    resource = queries.get_resource(session, resource_id, context.clock.now())
    visible = scope.visible_ids(session, user)
    if resource is None or (visible is not None and resource_id not in visible):
        raise HTTPException(404, "Resource not found")
    source = session.get(SourceRow, resource.source_id)
    if source is None:
        return []
    return [
        CheckView(
            at=c.at, signal=c.signal, status=c.status, detail=c.detail,
            milliseconds=c.milliseconds, retried=c.retried,
        )
        for c in context.checks(source.name, resource.external_id)
    ]  # fmt: skip


@router.get("/relations", operation_id="listRelations")
def list_relations(
    session: SessionDep, user: UserDep, cursor: Cursor = None, limit: Limit = 100
) -> RelationPage:
    """Relations between resources the user sees."""
    page = queries.list_relations(session, cursor=cursor, limit=limit)
    visible = scope.visible_ids(session, user)
    items = [
        r for r in page.items if visible is None or (r.from_id in visible and r.to_id in visible)
    ]
    return RelationPage(items=items, next_cursor=page.next_cursor)


@router.get("/topology", operation_id="getTopology")
def get_topology(session: SessionDep, context: ContextDep, user: UserDep) -> TopologyView:
    """All current resources and relations at once (in the user's area), for the views."""
    view = queries.get_topology(session, context.clock.now())
    return scope.topology(view, scope.visible_ids(session, user))
