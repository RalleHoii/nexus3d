"""Inventory queries. Statuses are evaluated against ``now`` at read time."""

import uuid
from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from nexus3d.domain import Capability, EventKind, ResourceType, Status, SyncErrorCode
from nexus3d.incidents.models import EventRow
from nexus3d.inventory.models import RelationRow, ResourceRow, SourceRow, StatusSampleRow
from nexus3d.inventory.status import evaluate_signal, overall_status
from nexus3d.inventory.views import (
    RelationView,
    ResourceDetailView,
    ResourceView,
    SignalView,
    SourceView,
    TopologyView,
)

TOPOLOGY_LIMIT = 5000
_BATCH_SIZE = 200


@dataclass(frozen=True, slots=True)
class Page[T]:
    items: list[T]
    next_cursor: str | None


def list_sources(
    session: Session, capabilities: dict[str, frozenset[Capability]]
) -> list[SourceView]:
    """The configured sources (keys of ``capabilities``); removed ones are left out."""
    rows = session.scalars(
        select(SourceRow).where(SourceRow.name.in_(capabilities)).order_by(SourceRow.name)
    )
    return [
        SourceView(
            id=row.id,
            name=row.name,
            kind=row.kind,
            capabilities=sorted(capabilities.get(row.name, frozenset())),
            last_sync_at=row.last_sync_at,
            last_sync_error=_code(row.last_sync_error),
            last_sync_detail=_detail(row.last_sync_error),
        )
        for row in rows
    ]


def _code(stored: str | None) -> SyncErrorCode | None:
    """``code`` or ``code:detail`` (record_sync_failure); a code of an older version that
    this one does not know reads as internal."""
    if not stored:
        return None
    try:
        return SyncErrorCode(stored.split(":", 1)[0])
    except ValueError:
        return SyncErrorCode.INTERNAL


def _detail(stored: str | None) -> str | None:
    return stored.split(":", 1)[1] if stored and ":" in stored else None


def _signals(
    session: Session, resource_ids: Sequence[uuid.UUID], now: datetime
) -> dict[uuid.UUID, list[SignalView]]:
    result: dict[uuid.UUID, list[SignalView]] = defaultdict(list)
    if not resource_ids:
        return result
    samples = session.scalars(
        select(StatusSampleRow)
        .where(StatusSampleRow.resource_id.in_(resource_ids))
        .order_by(StatusSampleRow.signal)
    )
    for s in samples:
        effective = evaluate_signal(s.status, s.observed_at, s.ttl_seconds, now)
        result[s.resource_id].append(
            SignalView(
                signal=s.signal,
                status=effective.status,
                reported_status=effective.reported_status,
                stale=effective.stale,
                observed_at=s.observed_at,
                collected_at=s.collected_at,
                ttl_seconds=s.ttl_seconds,
                detail=s.detail,
                simulated=s.simulated,
                unconfirmed=s.unconfirmed and not effective.stale,
            )
        )
    return result


def _confirmed(signal: SignalView) -> Status:
    """What a signal counts as for incidents, alerts and history: a failure that is not
    confirmed yet counts as healthy (ADR 0029 addendum)."""
    return Status.HEALTHY if signal.unconfirmed else signal.status


@dataclass(frozen=True, slots=True)
class CurrentState:
    status: Status
    simulated: bool
    """Any current (non-stale) signal is simulated."""
    observed: Status = Status.UNKNOWN
    """The worst of the signals that are not simulated: what is really observed."""


def current_state(session: Session, now: datetime) -> dict[uuid.UUID, CurrentState]:
    """Effective status of every present resource (stale signals count as unknown)."""
    rows = list(session.scalars(select(ResourceRow).where(ResourceRow.removed_at.is_(None))))
    signals = _signals(session, [r.id for r in rows], now)
    result = {}
    for r in rows:
        own = signals.get(r.id, [])
        result[r.id] = CurrentState(
            status=overall_status((_confirmed(s) for s in own), r.type),
            simulated=any(s.simulated and not s.stale for s in own),
            observed=overall_status((_confirmed(s) for s in own if not s.simulated), r.type),
        )
    return result


FLAP_WINDOW = timedelta(minutes=30)
FLAP_CHANGES = 5
"""Status changes within the window that mark a resource as flapping (ADR 0029)."""


def flapping(session: Session, ids: Collection[uuid.UUID], now: datetime) -> set[uuid.UUID]:
    """Resources whose status really changed five times or more in the last 30
    minutes; a rehearsal or simulation does not make anything flap."""
    if not ids:
        return set()
    query = (
        select(EventRow.resource_id)
        .where(
            EventRow.kind == EventKind.STATUS_CHANGED,
            EventRow.at >= now - FLAP_WINDOW,
            EventRow.simulated.is_(False),
            EventRow.resource_id.is_not(None),
        )
        .group_by(EventRow.resource_id)
        .having(func.count() >= FLAP_CHANGES)
    )
    wanted = set(ids)
    if len(wanted) <= 500:
        query = query.where(EventRow.resource_id.in_(wanted))
    return {rid for (rid,) in session.execute(query) if rid in wanted}


def _resource_view(
    row: ResourceRow, signals: list[SignalView], flaps: Collection[uuid.UUID] = ()
) -> ResourceView:
    return ResourceView(
        id=row.id,
        source_id=row.source_id,
        external_id=row.external_id,
        type=row.type,
        name=row.name,
        zone=row.zone,
        attributes=row.attributes,
        tags=list(row.tags or []),
        status=overall_status((s.status for s in signals), row.type),
        stale=any(s.stale for s in signals),
        simulated=any(s.simulated and not s.stale for s in signals),
        unconfirmed=any(s.unconfirmed for s in signals)
        and overall_status((_confirmed(s) for s in signals), row.type)
        != overall_status((s.status for s in signals), row.type),
        flapping=row.id in flaps,
        failing_since=row.failing_since,
        last_seen_at=row.last_seen_at,
    )


def _relation_view(row: RelationRow) -> RelationView:
    return RelationView(
        id=row.id, type=row.type, origin=row.origin, from_id=row.from_id, to_id=row.to_id
    )


def list_resources(
    session: Session,
    now: datetime,
    *,
    types: Sequence[ResourceType] = (),
    statuses: Sequence[Status] = (),
    zone: str | None = None,
    zones: Collection[str] | None = None,
    cursor: uuid.UUID | None = None,
    limit: int = 100,
) -> Page[ResourceView]:
    """Resources ordered by id. Status is computed per row, so it is filtered in memory.
    ``zones``: only resources in these zones (None: all)."""
    query = select(ResourceRow).where(ResourceRow.removed_at.is_(None)).order_by(ResourceRow.id)
    if zones is not None:
        query = query.where(ResourceRow.zone.in_(zones))
    if types:
        query = query.where(ResourceRow.type.in_(types))
    if zone is not None:
        query = query.where(ResourceRow.zone == zone)
    if cursor is not None:
        query = query.where(ResourceRow.id > cursor)

    items: list[ResourceView] = []
    has_more = False
    batch_size = max(limit, _BATCH_SIZE)
    offset = 0
    while not has_more:
        rows = list(session.scalars(query.offset(offset).limit(batch_size)))
        if not rows:
            break
        offset += len(rows)
        signals = _signals(session, [r.id for r in rows], now)
        flaps = flapping(session, [r.id for r in rows], now)
        for row in rows:
            view = _resource_view(row, signals.get(row.id, []), flaps)
            if statuses and view.status not in statuses:
                continue
            if len(items) == limit:
                has_more = True
                break
            items.append(view)
    next_cursor = str(items[-1].id) if has_more and items else None
    return Page(items=items, next_cursor=next_cursor)


def get_resource(
    session: Session, resource_id: uuid.UUID, now: datetime
) -> ResourceDetailView | None:
    row = session.get(ResourceRow, resource_id)
    if row is None or row.removed_at is not None:
        return None
    signals = _signals(session, [row.id], now).get(row.id, [])
    relations = list(
        session.scalars(
            select(RelationRow)
            .where(or_(RelationRow.from_id == row.id, RelationRow.to_id == row.id))
            .order_by(RelationRow.id)
        )
    )
    base = _resource_view(row, signals, flapping(session, [row.id], now))
    return ResourceDetailView(
        **base.model_dump(),
        signals=signals,
        relations_out=[_relation_view(r) for r in relations if r.from_id == row.id],
        relations_in=[_relation_view(r) for r in relations if r.to_id == row.id],
    )


def list_relations(
    session: Session, *, cursor: uuid.UUID | None = None, limit: int = 100
) -> Page[RelationView]:
    query = select(RelationRow).order_by(RelationRow.id).limit(limit + 1)
    if cursor is not None:
        query = query.where(RelationRow.id > cursor)
    rows = list(session.scalars(query))
    items = [_relation_view(r) for r in rows[:limit]]
    next_cursor = str(items[-1].id) if len(rows) > limit else None
    return Page(items=items, next_cursor=next_cursor)


def get_topology(session: Session, now: datetime, limit: int = TOPOLOGY_LIMIT) -> TopologyView:
    rows = list(
        session.scalars(
            select(ResourceRow)
            .where(ResourceRow.removed_at.is_(None))
            .order_by(ResourceRow.id)
            .limit(limit + 1)
        )
    )
    truncated = len(rows) > limit
    rows = rows[:limit]
    ids = [r.id for r in rows]
    signals = _signals(session, ids, now)
    flaps = flapping(session, ids, now)
    id_set = set(ids)
    relations = [
        _relation_view(r)
        for r in session.scalars(select(RelationRow).order_by(RelationRow.id))
        if r.from_id in id_set and r.to_id in id_set
    ]
    return TopologyView(
        generated_at=now,
        resources=[_resource_view(r, signals.get(r.id, []), flaps) for r in rows],
        relations=relations,
        truncated=truncated,
    )
