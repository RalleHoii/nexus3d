import uuid
from collections import defaultdict
from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from nexus3d.domain import IncidentState, MemberRole
from nexus3d.incidents.detection import FAILING, blast_radius, load_graph
from nexus3d.incidents.models import EventRow, IncidentMemberRow, IncidentRow
from nexus3d.incidents.views import (
    EventView,
    IncidentDetailView,
    IncidentMemberView,
    IncidentView,
)
from nexus3d.inventory.models import ResourceRow


def _names(session: Session, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = session.execute(select(ResourceRow.id, ResourceRow.name).where(ResourceRow.id.in_(ids)))
    return {rid: name for rid, name in rows}


def event_views(session: Session, rows: Sequence[EventRow]) -> list[EventView]:
    names = _names(session, {r.resource_id for r in rows if r.resource_id})
    return [
        EventView(
            id=r.id,
            at=r.at,
            kind=r.kind,
            resource_id=r.resource_id,
            resource_name=names.get(r.resource_id) if r.resource_id else None,
            incident_id=r.incident_id,
            from_status=r.from_status,
            to_status=r.to_status,
            detail=r.detail,
            simulated=r.simulated,
        )
        for r in rows
    ]


def list_events(
    session: Session, *, before: uuid.UUID | None = None, limit: int = 100
) -> tuple[list[EventView], str | None]:
    """Newest first. ``before`` is the cursor (id of the last event of the previous page)."""
    query = select(EventRow).order_by(EventRow.id.desc()).limit(limit + 1)
    if before is not None:
        query = query.where(EventRow.id < before)
    rows = list(session.scalars(query))
    page = rows[:limit]
    cursor = str(page[-1].id) if len(rows) > limit and page else None
    return event_views(session, page), cursor


def _members(session: Session, incident_id: uuid.UUID) -> list[IncidentMemberRow]:
    return list(
        session.scalars(
            select(IncidentMemberRow)
            .where(IncidentMemberRow.incident_id == incident_id)
            .order_by(IncidentMemberRow.joined_at, IncidentMemberRow.resource_id)
        )
    )


def _incident_view(row: IncidentRow, members: Sequence[IncidentMemberRow]) -> IncidentView:
    origin = next((m.resource_id for m in members if m.role == MemberRole.SUSPECTED_ORIGIN), None)
    return IncidentView(
        id=row.id,
        title=row.title,
        state=row.state,
        severity=row.severity,
        simulated=row.simulated,
        opened_at=row.opened_at,
        updated_at=row.updated_at,
        resolved_at=row.resolved_at,
        suspected_origin_id=origin,
        member_count=len(members),
    )


def list_incidents(
    session: Session, *, state: IncidentState | None = None, limit: int = 50
) -> list[IncidentView]:
    query = select(IncidentRow).order_by(IncidentRow.opened_at.desc(), IncidentRow.id.desc())
    if state is not None:
        query = query.where(IncidentRow.state == state)
    rows = list(session.scalars(query.limit(limit)))
    members: dict[uuid.UUID, list[IncidentMemberRow]] = defaultdict(list)
    for m in session.scalars(
        select(IncidentMemberRow).where(IncidentMemberRow.incident_id.in_([r.id for r in rows]))
    ):
        members[m.incident_id].append(m)
    return [_incident_view(r, members[r.id]) for r in rows]


def get_incident(session: Session, incident_id: uuid.UUID) -> IncidentDetailView | None:
    row = session.get(IncidentRow, incident_id)
    if row is None:
        return None
    members = _members(session, incident_id)
    names = _names(session, {m.resource_id for m in members})
    failing = {m.resource_id for m in members if m.status in FAILING}
    impacted: list[uuid.UUID] = []
    if row.state == IncidentState.OPEN:
        # Only resources that are not failing themselves (they may be part of
        # another incident) count as "possibly impacted".
        failing_anywhere = set(
            session.scalars(
                select(ResourceRow.id).where(
                    ResourceRow.last_status.in_(FAILING), ResourceRow.removed_at.is_(None)
                )
            )
        )
        impacted = sorted(blast_radius(load_graph(session), failing) - failing_anywhere)
    events = list(
        session.scalars(
            select(EventRow).where(EventRow.incident_id == incident_id).order_by(EventRow.id)
        )
    )
    return IncidentDetailView(
        **_incident_view(row, members).model_dump(),
        members=[
            IncidentMemberView(
                resource_id=m.resource_id,
                resource_name=names.get(m.resource_id, "removed resource"),
                role=m.role,
                status=m.status,
                joined_at=m.joined_at,
            )
            for m in members
        ],
        impacted_ids=impacted,
        events=event_views(session, events),
    )


def prune_incidents(session: Session, keep_resolved: int) -> None:
    """Keep only the newest ``keep_resolved`` resolved incidents (members cascade)."""
    cutoff = session.scalar(
        select(IncidentRow.resolved_at)
        .where(IncidentRow.state == IncidentState.RESOLVED)
        .order_by(IncidentRow.resolved_at.desc(), IncidentRow.id.desc())
        .offset(keep_resolved)
        .limit(1)
    )
    if cutoff is not None:
        stale = select(IncidentRow.id).where(
            IncidentRow.state == IncidentState.RESOLVED, IncidentRow.resolved_at <= cutoff
        )
        session.execute(delete(IncidentMemberRow).where(IncidentMemberRow.incident_id.in_(stale)))
        session.execute(delete(IncidentRow).where(IncidentRow.id.in_(stale)))


def prune_events(session: Session, keep: int) -> None:
    """Keep only the newest ``keep`` events."""
    cutoff = session.scalar(select(EventRow.id).order_by(EventRow.id.desc()).offset(keep).limit(1))
    if cutoff is not None:
        session.execute(delete(EventRow).where(EventRow.id <= cutoff))
