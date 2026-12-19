"""Inventory queries. Statuses are evaluated against ``now`` at read time."""

import uuid
from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from nexus3d.domain import (
    AttributeValue,
    Capability,
    EventKind,
    RelationType,
    ResourceType,
    Status,
    SyncErrorCode,
)
from nexus3d.incidents.models import EventRow
from nexus3d.inventory.models import RelationRow, ResourceRow, SourceRow, StatusSampleRow
from nexus3d.inventory.status import evaluate_signal, overall_status
from nexus3d.inventory.views import (
    RelationView,
    ResourceDetailView,
    ResourcePart,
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


def resource_counts(session: Session, visible: set[uuid.UUID] | None) -> dict[str, int]:
    """Present resources per source name; with ``visible``, only those."""
    query = (
        select(SourceRow.name, func.count(ResourceRow.id))
        .join(ResourceRow, ResourceRow.source_id == SourceRow.id)
        .where(ResourceRow.removed_at.is_(None))
        .group_by(SourceRow.name)
    )
    if visible is not None:
        query = query.where(ResourceRow.id.in_(visible))
    return {name: count for name, count in session.execute(query)}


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
class Merges:
    """Records shown as part of another resource (a Docker host on its Proxmox guest,
    homelab test 2026-11-03): two records, one resource in every view."""

    into: dict[uuid.UUID, uuid.UUID]
    """Part -> the resource it is shown as."""
    parts: dict[uuid.UUID, list[ResourceRow]]
    """Resource -> its parts, by id."""

    def resolve(self, resource_id: uuid.UUID) -> uuid.UUID:
        return self.into.get(resource_id, resource_id)


def merges(session: Session) -> Merges:
    """Only where both are present; a part of something removed is shown on its own."""
    rows = list(
        session.scalars(
            select(ResourceRow)
            .where(ResourceRow.merged_into.is_not(None), ResourceRow.removed_at.is_(None))
            .order_by(ResourceRow.id)
        )
    )
    if not rows:
        return Merges({}, {})
    present = set(
        session.scalars(
            select(ResourceRow.id).where(
                ResourceRow.id.in_({r.merged_into for r in rows}),
                ResourceRow.removed_at.is_(None),
                ResourceRow.merged_into.is_(None),
            )
        )
    )
    into: dict[uuid.UUID, uuid.UUID] = {}
    parts: dict[uuid.UUID, list[ResourceRow]] = defaultdict(list)
    for r in rows:
        if r.merged_into in present:
            into[r.id] = r.merged_into
            parts[r.merged_into].append(r)
    return Merges(into, dict(parts))


def _folded(signal: SignalView, part_id: uuid.UUID) -> SignalView:
    """A part's signal on the resource it is part of: the guest runs, so what fails on
    its Docker host (or cannot be read) makes it degraded, never down."""
    status = Status.DEGRADED if signal.status in (Status.DOWN, Status.UNKNOWN) else signal.status
    detail = "Docker on it cannot be read" if signal.stale else signal.detail
    return signal.model_copy(update={"status": status, "detail": detail, "part_id": part_id})


def _merged_signals(
    session: Session, ids: Sequence[uuid.UUID], now: datetime, merged: Merges
) -> dict[uuid.UUID, list[SignalView]]:
    """Each resource's own signals and those of its parts."""
    part_rows = [p for rid in ids for p in merged.parts.get(rid, [])]
    signals = _signals(session, [*ids, *(p.id for p in part_rows)], now)
    for p in part_rows:
        target = merged.into[p.id]
        signals[target] = [
            *signals.get(target, []),
            *(_folded(s, p.id) for s in signals.get(p.id, [])),
        ]
        signals.pop(p.id, None)
    return signals


def _part_details(
    session: Session, resources: Sequence[ResourceRow], merged: Merges
) -> dict[uuid.UUID, tuple[list[ResourcePart], dict[str, AttributeValue]]]:
    """For each resource with parts: the parts, and the details they add (what Docker
    reports, how many containers and networks run on it)."""
    wanted = {r.id: merged.parts[r.id] for r in resources if r.id in merged.parts}
    if not wanted:
        return {}
    part_ids = [p.id for parts in wanted.values() for p in parts]
    counts: dict[tuple[uuid.UUID, ResourceType], int] = defaultdict(int)
    for to_id, kind, n in session.execute(
        select(RelationRow.to_id, ResourceRow.type, func.count())
        .join(ResourceRow, ResourceRow.id == RelationRow.from_id)
        .where(
            RelationRow.to_id.in_(part_ids),
            RelationRow.type == RelationType.RUNS_ON,
            ResourceRow.removed_at.is_(None),
        )
        .group_by(RelationRow.to_id, ResourceRow.type)
    ):
        counts[(to_id, kind)] += n
    out: dict[uuid.UUID, tuple[list[ResourcePart], dict[str, AttributeValue]]] = {}
    for rid, parts in wanted.items():
        extra: dict[str, AttributeValue] = {}
        for p in parts:
            for key, value in (p.attributes or {}).items():
                extra.setdefault(key, value)
            for kind, key in (
                (ResourceType.CONTAINER, "containers"),
                (ResourceType.NETWORK, "networks"),
            ):
                if counts[(p.id, kind)]:
                    extra[key] = int(extra.get(key, 0)) + counts[(p.id, kind)]
        views = [
            ResourcePart(
                id=p.id, source_id=p.source_id, external_id=p.external_id, type=p.type, name=p.name
            )
            for p in parts
        ]
        out[rid] = (views, extra)
    return out


@dataclass(frozen=True, slots=True)
class CurrentState:
    status: Status
    simulated: bool
    """Any current (non-stale) signal is simulated."""
    observed: Status = Status.UNKNOWN
    """The worst of the signals that are not simulated: what is really observed."""


def current_state(session: Session, now: datetime) -> dict[uuid.UUID, CurrentState]:
    """Effective status of every present resource (stale signals count as unknown)."""
    merged = merges(session)
    rows = [
        r
        for r in session.scalars(select(ResourceRow).where(ResourceRow.removed_at.is_(None)))
        if r.id not in merged.into
    ]
    signals = _merged_signals(session, [r.id for r in rows], now, merged)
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
    row: ResourceRow,
    signals: list[SignalView],
    flaps: Collection[uuid.UUID] = (),
    parts: tuple[list[ResourcePart], dict[str, AttributeValue]] | None = None,
) -> ResourceView:
    part_views, extra = parts or ([], {})
    return ResourceView(
        id=row.id,
        source_id=row.source_id,
        external_id=row.external_id,
        type=row.type,
        name=row.name,
        zone=row.zone,
        attributes={**extra, **row.attributes},
        tags=list(row.tags or []),
        status=overall_status((s.status for s in signals), row.type),
        # Its own reading; a part that cannot be read shows as degraded instead.
        stale=any(s.stale for s in signals if s.part_id is None),
        parts=part_views,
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


def _relation_views(rows: Iterable[RelationRow], merged: Merges) -> list[RelationView]:
    """Relations as the views show them: a part's lead to the resource it is part of;
    one between the two, or a second of the same kind, is left out."""
    out: list[RelationView] = []
    seen: set[tuple[uuid.UUID, uuid.UUID, RelationType]] = set()
    for row in rows:
        a, b = merged.resolve(row.from_id), merged.resolve(row.to_id)
        if a == b or (a, b, row.type) in seen:
            continue
        seen.add((a, b, row.type))
        view = _relation_view(row)
        out.append(
            view
            if (a, b) == (row.from_id, row.to_id)
            else view.model_copy(update={"from_id": a, "to_id": b})
        )
    return out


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
    merged = merges(session)
    query = select(ResourceRow).where(ResourceRow.removed_at.is_(None)).order_by(ResourceRow.id)
    if merged.into:
        query = query.where(ResourceRow.id.not_in(list(merged.into)))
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
        signals = _merged_signals(session, [r.id for r in rows], now, merged)
        flaps = flapping(session, [r.id for r in rows], now)
        details = _part_details(session, rows, merged)
        for row in rows:
            view = _resource_view(row, signals.get(row.id, []), flaps, details.get(row.id))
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
    merged = merges(session)
    if row is None or row.removed_at is not None or row.id in merged.into:
        return None
    signals = _merged_signals(session, [row.id], now, merged).get(row.id, [])
    own = {row.id, *(p.id for p in merged.parts.get(row.id, []))}
    relations = _relation_views(
        session.scalars(
            select(RelationRow)
            .where(or_(RelationRow.from_id.in_(own), RelationRow.to_id.in_(own)))
            .order_by(RelationRow.id)
        ),
        merged,
    )
    base = _resource_view(
        row,
        signals,
        flapping(session, [row.id], now),
        _part_details(session, [row], merged).get(row.id),
    )
    return ResourceDetailView(
        **base.model_dump(),
        signals=signals,
        relations_out=[r for r in relations if r.from_id == row.id],
        relations_in=[r for r in relations if r.to_id == row.id],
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
    merged = merges(session)
    query = select(ResourceRow).where(ResourceRow.removed_at.is_(None))
    if merged.into:
        query = query.where(ResourceRow.id.not_in(list(merged.into)))
    rows = list(session.scalars(query.order_by(ResourceRow.id).limit(limit + 1)))
    truncated = len(rows) > limit
    rows = rows[:limit]
    ids = [r.id for r in rows]
    signals = _merged_signals(session, ids, now, merged)
    flaps = flapping(session, ids, now)
    details = _part_details(session, rows, merged)
    id_set = set(ids)
    relations = [
        r
        for r in _relation_views(
            session.scalars(select(RelationRow).order_by(RelationRow.id)), merged
        )
        if r.from_id in id_set and r.to_id in id_set
    ]
    return TopologyView(
        generated_at=now,
        resources=[
            _resource_view(r, signals.get(r.id, []), flaps, details.get(r.id)) for r in rows
        ],
        relations=relations,
        truncated=truncated,
    )
