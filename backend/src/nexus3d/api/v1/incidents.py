import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from nexus3d.api import scope as area
from nexus3d.api.context import AppContext, ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import (
    SESSION_COOKIE,
    CurrentUser,
    UserDep,
    scope_of,
    second_factor_required,
)
from nexus3d.auth.service import resolve_session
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
def stream_events(request: Request, context: ContextDep, user: UserDep) -> StreamingResponse:
    """Server-Sent Events: each message is a JSON `StreamMessage` (`event` or `resync`),
    only with events the user may see. The session and the user's area are checked
    again for every message: the stream ends with the session, a disabled account or a
    narrowed area applies at once."""
    if context.broadcaster.full:
        raise HTTPException(503, "Too many open event streams")
    current = _viewer(context, request.cookies.get(SESSION_COOKIE, ""))
    return StreamingResponse(
        context.broadcaster.stream(
            select=_selector(context, current), alive=lambda: current() is not None
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _viewer(context: AppContext, token: str) -> Callable[[], CurrentUser | None]:
    """Who holds the session ``token`` now, with its area; None once it may no longer
    see anything (session ended or expired, account disabled, second factor due)."""

    def current() -> CurrentUser | None:
        with context.session_factory() as session:
            resolved = resolve_session(session, token, context.clock.now()) if token else None
            if resolved is None:
                return None
            row, held = resolved
            if row.disabled_at is not None or held.pending_mfa:
                return None
            # As for every other request: a portal's own sign-in counts instead (ADR 0033).
            if not held.via_proxy and second_factor_required(context, session, row):
                return None
            return CurrentUser(
                id=str(row.id), username=row.username, role=row.role, zones=scope_of(session, row)
            )

    return current


def _selector(
    context: AppContext, current: Callable[[], CurrentUser | None]
) -> Callable[[EventView], EventView | None]:
    """Each event as the stream's user may see it, checked against the inventory and
    the user's area of the moment."""

    def select(event: EventView) -> EventView | None:
        user = current()
        if user is None:
            return None
        if user.everything:
            return event
        with context.session_factory() as session:
            row = session.get(EventRow, event.id)
            if row is None:
                return None
            shown = queries.event_views(session, [row], _visibility(session, user))
        return shown[0] if shown else None

    return select
