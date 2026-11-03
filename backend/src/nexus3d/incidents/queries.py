import re
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from nexus3d.domain import EventKind, IncidentState, MemberRole
from nexus3d.incidents.detection import FAILING, OBSERVER, blast_radius, load_graph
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


OUTSIDE_TITLE = "Incident outside your area"
SOURCE_EVENTS = frozenset({EventKind.SYNC_FAILED, EventKind.SYNC_RECOVERED})


@dataclass(frozen=True, slots=True)
class Visibility:
    """What a user with a scope sees (ADR 0020); None in place of it means everything."""

    resources: set[uuid.UUID]
    sources: set[str]


_AFFECTED = re.compile(r" · \d+ affected$")


def titles_for(
    session: Session, ids: set[uuid.UUID], visible: set[uuid.UUID]
) -> dict[uuid.UUID, str | None]:
    """Incident id -> the title to show, or None when no member is visible. A title
    naming an origin outside the area is replaced."""
    if not ids:
        return {}
    members: dict[uuid.UUID, list[IncidentMemberRow]] = defaultdict(list)
    for m in session.scalars(
        select(IncidentMemberRow).where(IncidentMemberRow.incident_id.in_(ids))
    ):
        members[m.incident_id].append(m)
    incidents = {
        r.id: r for r in session.scalars(select(IncidentRow).where(IncidentRow.id.in_(ids)))
    }
    titles = {i: r.title for i, r in incidents.items()}
    out: dict[uuid.UUID, str | None] = {}
    for incident_id in ids:
        mine = [m for m in members[incident_id] if m.resource_id in visible]
        origin = next(
            (m for m in members[incident_id] if m.role == MemberRole.SUSPECTED_ORIGIN), None
        )
        if not mine:
            out[incident_id] = None
        elif incidents[incident_id].cause == OBSERVER:  # names nothing of anyone's
            out[incident_id] = titles[incident_id]
        elif origin is not None and origin.resource_id in visible:
            title = titles.get(incident_id) or ""
            if len(mine) < len(members[incident_id]):
                # Count only what the user sees: the total tells of hidden resources.
                base = _AFFECTED.sub("", title)
                title = base if len(mine) == 1 else f"{base} · {len(mine) - 1} affected"
            out[incident_id] = title
        else:
            out[incident_id] = f"{OUTSIDE_TITLE} · {len(mine)} of yours affected"
    return out


def _sees(
    row: EventRow, scope: Visibility, titles: dict[uuid.UUID, str | None]
) -> tuple[bool, str | None]:
    """Whether an event is shown, and its detail."""
    if row.resource_id is not None:
        shown = row.resource_id in scope.resources
        if shown and row.incident_id is not None:
            return True, titles.get(row.incident_id) or row.detail  # the title as seen
        return shown, row.detail
    if row.incident_id is not None:
        title = titles.get(row.incident_id)
        return title is not None, title
    if row.kind is EventKind.STATUS_CHANGED:
        return False, None  # of a resource removed since: nothing to place it by
    if row.kind in SOURCE_EVENTS:
        name = (row.detail or "").split(":", 1)[0]
        return name in scope.sources, row.detail
    # Starting or stopping a fault of the demo: its titles name resources of any zone,
    # so the simulation is only for those who see everything.
    return False, None


def event_views(
    session: Session, rows: Sequence[EventRow], scope: Visibility | None = None
) -> list[EventView]:
    if scope is not None:
        titles = titles_for(
            session, {r.incident_id for r in rows if r.incident_id}, scope.resources
        )
        kept: list[EventRow] = []
        details: dict[uuid.UUID, str | None] = {}
        for r in rows:
            shown, detail = _sees(r, scope, titles)
            if shown:
                kept.append(r)
                details[r.id] = detail
        rows = kept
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
            detail=details[r.id] if scope is not None else r.detail,
            simulated=r.simulated,
        )
        for r in rows
    ]


SCAN_BATCH = 200
MEMBER_EVENTS = 200
"""Status changes of its members an incident's details show at most."""
SCAN_LIMIT = 5000
"""Events looked at for one page of a scoped user at most."""


def list_events(
    session: Session,
    *,
    before: uuid.UUID | None = None,
    limit: int = 100,
    scope: Visibility | None = None,
) -> tuple[list[EventView], str | None]:
    """Newest first. ``before`` is the cursor (id of the last event of the previous page).
    For a scoped user the page holds up to ``limit`` events they see, not the newest
    ``limit`` of all of which they see few (other zones may be busy)."""
    if scope is None:
        query = select(EventRow).order_by(EventRow.id.desc()).limit(limit + 1)
        if before is not None:
            query = query.where(EventRow.id < before)
        rows = list(session.scalars(query))
        page = rows[:limit]
        cursor = str(page[-1].id) if len(rows) > limit and page else None
        return event_views(session, page, scope), cursor
    out: list[EventView] = []
    scanned = 0
    last = before
    while len(out) < limit and scanned < SCAN_LIMIT:
        query = select(EventRow).order_by(EventRow.id.desc()).limit(SCAN_BATCH)
        if last is not None:
            query = query.where(EventRow.id < last)
        rows = list(session.scalars(query))
        if not rows:
            return out, None
        scanned += len(rows)
        views = event_views(session, rows, scope)  # one set of queries per batch
        if len(out) + len(views) >= limit:
            out.extend(views[: limit - len(out)])
            return out, str(out[-1].id)
        out.extend(views)
        last = rows[-1].id
        if len(rows) < SCAN_BATCH:
            return out, None
    return out, str(last) if last is not None else None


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
        cause="observer" if row.cause == OBSERVER else None,
    )


def list_incidents(
    session: Session,
    *,
    state: IncidentState | None = None,
    limit: int = 50,
    visible: set[uuid.UUID] | None = None,
) -> list[IncidentView]:
    """Newest first; with ``visible``, only incidents with a visible member, as the
    user may see them."""
    query = select(IncidentRow).order_by(IncidentRow.opened_at.desc(), IncidentRow.id.desc())
    if state is not None:
        query = query.where(IncidentRow.state == state)
    if visible is not None:
        # Only incidents the user can see count towards the limit.
        query = query.where(
            IncidentRow.id.in_(
                select(IncidentMemberRow.incident_id).where(
                    IncidentMemberRow.resource_id.in_(visible)
                )
            )
        )
    rows = list(session.scalars(query.limit(limit)))
    members: dict[uuid.UUID, list[IncidentMemberRow]] = defaultdict(list)
    for m in session.scalars(
        select(IncidentMemberRow).where(IncidentMemberRow.incident_id.in_([r.id for r in rows]))
    ):
        members[m.incident_id].append(m)
    if visible is None:
        return [_incident_view(r, members[r.id]) for r in rows]
    titles = titles_for(session, {r.id for r in rows}, visible)
    return [
        _scoped_view(_incident_view(r, members[r.id]), members[r.id], visible, titles[r.id])
        for r in rows
        if titles[r.id] is not None
    ]


def _scoped_view(
    view: IncidentView,
    members: Sequence[IncidentMemberRow],
    visible: set[uuid.UUID],
    title: str | None,
) -> IncidentView:
    origin = view.suspected_origin_id
    return view.model_copy(
        update={
            "title": title,
            "suspected_origin_id": origin if origin in visible else None,
            "member_count": sum(1 for m in members if m.resource_id in visible),
        }
    )


def get_incident(
    session: Session, incident_id: uuid.UUID, scope: Visibility | None = None
) -> IncidentDetailView | None:
    """With ``scope``: None unless a member is visible; then only what is visible."""
    row = session.get(IncidentRow, incident_id)
    if row is None:
        return None
    members = _members(session, incident_id)
    title: str | None = row.title
    if scope is not None:
        title = titles_for(session, {incident_id}, scope.resources)[incident_id]
        if title is None:
            return None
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
    # And how its members' statuses went while it lasted (the product review: the panel
    # told when the incident opened and closed, not what happened in between).
    during = select(EventRow).where(
        EventRow.kind == EventKind.STATUS_CHANGED,
        EventRow.resource_id.in_([m.resource_id for m in members]),
        EventRow.at >= row.opened_at,
    )
    if row.resolved_at is not None:
        during = during.where(EventRow.at <= row.resolved_at)
    seen = {e.id for e in events}
    events += [
        e
        for e in session.scalars(during.order_by(EventRow.id).limit(MEMBER_EVENTS))
        if e.id not in seen
    ]
    events.sort(key=lambda e: e.id)
    base = _incident_view(row, members)
    if scope is not None:
        base = _scoped_view(base, members, scope.resources, title)
        members = [m for m in members if m.resource_id in scope.resources]
        impacted = [i for i in impacted if i in scope.resources]
    return IncidentDetailView(
        **base.model_dump(),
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
        events=event_views(session, events, scope),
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
