import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from nexus3d.api.context import ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.domain import ResourceType, Status
from nexus3d.inventory import queries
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
def list_sources(session: SessionDep, context: ContextDep) -> list[SourceView]:
    console = {s.name for s in store.load(session).sources}
    files = {s.name for s in context.pinned.file_sources}

    def managed(name: str) -> Literal["console", "file", "server"]:
        if name in files:
            return "file"  # nexus.yaml wins over a console source of the same name
        return "console" if name in console else "server"

    return [
        s.model_copy(update={"managed_by": managed(s.name)})
        for s in queries.list_sources(session, context.live.capabilities)
    ]


@router.get("/resources", operation_id="listResources")
def list_resources(
    session: SessionDep,
    context: ContextDep,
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
        cursor=cursor,
        limit=limit,
    )
    return ResourcePage(items=page.items, next_cursor=page.next_cursor)


@router.get("/resources/{resource_id}", operation_id="getResource")
def get_resource(
    resource_id: uuid.UUID, session: SessionDep, context: ContextDep
) -> ResourceDetailView:
    resource = queries.get_resource(session, resource_id, context.clock.now())
    if resource is None:
        raise HTTPException(404, "Resource not found")
    return resource


@router.get("/relations", operation_id="listRelations")
def list_relations(session: SessionDep, cursor: Cursor = None, limit: Limit = 100) -> RelationPage:
    page = queries.list_relations(session, cursor=cursor, limit=limit)
    return RelationPage(items=page.items, next_cursor=page.next_cursor)


@router.get("/topology", operation_id="getTopology")
def get_topology(session: SessionDep, context: ContextDep) -> TopologyView:
    """All current resources and relations at once, for the topology views."""
    return queries.get_topology(session, context.clock.now())
