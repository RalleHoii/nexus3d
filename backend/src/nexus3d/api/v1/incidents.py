import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from nexus3d.api import scope as area
from nexus3d.api.context import AppContext, ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import CurrentUser, UserDep
from nexus3d.domain import IncidentState
from nexus3d.incidents import queries
from nexus3d.incidents.models import EventRow
from nexus3d.incidents.queries import Visibility
from nexus3d.incidents.views import EventView, IncidentDetailView, IncidentView


def _visibility(session: Session, user: CurrentUser) -> Visibility | None:
    visible = area.visible_ids(session, user)
    if visible is None:
        return None
    return Visibility(resources=visible, sources=area.visible_sources(session, visible) or set())


router = APIRouter(tags=["incidents"], responses=PROBLEM_RESPONSES)


class EventPage(BaseModel):
    items: list[EventView]
    next_cursor: str | None


@router.get("/incidents", operation_id="listIncidents")
def list_incidents(
    session: SessionDep,
    user: UserDep,
    state: IncidentState | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[IncidentView]:
    """Newest first; only incidents with a member in the user's area."""
    visible = area.visible_ids(session, user)
    return queries.list_incidents(session, state=state, limit=limit, visible=visible)


@router.get("/incidents/{incident_id}", operation_id="getIncident")
def get_incident(incident_id: uuid.UUID, session: SessionDep, user: UserDep) -> IncidentDetailView:
    incident = queries.get_incident(session, incident_id, _visibility(session, user))
    if incident is None:
        raise HTTPException(404, "Incident not found")
    return incident


@router.get("/events", operation_id="listEvents")
def list_events(
    session: SessionDep,
    user: UserDep,
    cursor: Annotated[
        uuid.UUID | None, Query(description="Opaque cursor from a previous page's `next_cursor`.")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> EventPage:
    """Timeline events, newest first."""
    items, next_cursor = queries.list_events(
        session, before=cursor, limit=limit, scope=_visibility(session, user)
    )
    return EventPage(items=items, next_cursor=next_cursor)


@router.get(
    "/events/stream",
    operation_id="streamEvents",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}, 503: PROBLEM_RESPONSES[404]},
)
def stream_events(context: ContextDep, user: UserDep) -> StreamingResponse:
    """Server-Sent Events: each message is a JSON `StreamMessage` (`event` or `resync`),
    only with events the user may see."""
    if context.broadcaster.full:
        raise HTTPException(503, "Too many open event streams")
    select = None if user.everything else _selector(context, user)
    return StreamingResponse(
        context.broadcaster.stream(select=select),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _selector(context: AppContext, user: CurrentUser) -> Callable[[EventView], EventView | None]:
    """Each event as this user may see it, checked against the inventory of the moment."""

    def select(event: EventView) -> EventView | None:
        with context.session_factory() as session:
            row = session.get(EventRow, event.id)
            if row is None:
                return None
            shown = queries.event_views(session, [row], _visibility(session, user))
        return shown[0] if shown else None

    return select
