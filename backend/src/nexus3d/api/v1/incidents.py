import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from nexus3d.api.context import ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.domain import IncidentState
from nexus3d.incidents import queries
from nexus3d.incidents.views import EventView, IncidentDetailView, IncidentView

router = APIRouter(tags=["incidents"], responses=PROBLEM_RESPONSES)


class EventPage(BaseModel):
    items: list[EventView]
    next_cursor: str | None


@router.get("/incidents", operation_id="listIncidents")
def list_incidents(
    session: SessionDep,
    state: IncidentState | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[IncidentView]:
    """Newest first."""
    return queries.list_incidents(session, state=state, limit=limit)


@router.get("/incidents/{incident_id}", operation_id="getIncident")
def get_incident(incident_id: uuid.UUID, session: SessionDep) -> IncidentDetailView:
    incident = queries.get_incident(session, incident_id)
    if incident is None:
        raise HTTPException(404, "Incident not found")
    return incident


@router.get("/events", operation_id="listEvents")
def list_events(
    session: SessionDep,
    cursor: Annotated[
        uuid.UUID | None, Query(description="Opaque cursor from a previous page's `next_cursor`.")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> EventPage:
    """Timeline events, newest first."""
    items, next_cursor = queries.list_events(session, before=cursor, limit=limit)
    return EventPage(items=items, next_cursor=next_cursor)


@router.get(
    "/events/stream",
    operation_id="streamEvents",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}, 503: PROBLEM_RESPONSES[404]},
)
def stream_events(context: ContextDep) -> StreamingResponse:
    """Server-Sent Events: each message is a JSON `StreamMessage` (`event` or `resync`)."""
    if context.broadcaster.full:
        raise HTTPException(503, "Too many open event streams")
    return StreamingResponse(
        context.broadcaster.stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
