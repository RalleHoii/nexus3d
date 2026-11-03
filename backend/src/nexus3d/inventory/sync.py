"""Apply connector results to the stored inventory."""

import logging
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from nexus3d.connectors.base import InventorySnapshot, StatusObservation
from nexus3d.domain import SIMULATION_SIGNAL, RelationOrigin, RelationType, SyncErrorCode
from nexus3d.inventory.models import RelationRow, ResourceRow, SourceRow, StatusSampleRow

log = logging.getLogger(__name__)

CLOCK_SKEW_WARNING = timedelta(minutes=5)


class InvalidConnectorDataError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class SyncResult:
    resources: int
    relations: int
    observations: int
    skipped: int
    """Relations or observations referencing unknown resources."""


def validate_connector_output(
    snapshot: InventorySnapshot | None, observations: Sequence[StatusObservation]
) -> None:
    """Reject output that would corrupt the inventory, before anything is written."""
    if snapshot is not None:
        seen: set[str] = set()
        for record in snapshot.resources:
            if record.external_id in seen:
                raise InvalidConnectorDataError(f"duplicate external_id {record.external_id!r}")
            seen.add(record.external_id)
    for obs in observations:
        if obs.observed_at.tzinfo is None:
            raise InvalidConnectorDataError(f"naive observed_at for {obs.external_id!r}")
        if obs.ttl_seconds <= 0:
            raise InvalidConnectorDataError(f"non-positive ttl for {obs.external_id!r}")


def ensure_source(session: Session, name: str, kind: str, now: datetime) -> SourceRow:
    source = session.scalar(select(SourceRow).where(SourceRow.name == name))
    if source is None:
        source = SourceRow(name=name, kind=kind, created_at=now)
        session.add(source)
        session.flush()
    elif source.kind != kind:
        # The name now stands for another kind of source: its old resources are gone.
        for row in session.scalars(
            select(ResourceRow).where(
                ResourceRow.source_id == source.id, ResourceRow.removed_at.is_(None)
            )
        ):
            row.removed_at = now
        source.kind = kind
        source.last_sync_error = None
    return source


def _apply_resources(
    session: Session, source: SourceRow, snapshot: InventorySnapshot, now: datetime
) -> tuple[dict[str, ResourceRow], int, int]:
    existing = {
        row.external_id: row
        for row in session.scalars(select(ResourceRow).where(ResourceRow.source_id == source.id))
    }
    if snapshot.transient:
        # Gone for good, with their relations and samples (the database cascades).
        reported = {r.external_id for r in snapshot.resources}
        gone = [
            stale
            for ext, stale in existing.items()
            if ext.startswith(snapshot.transient) and ext not in reported
        ]
        if gone:
            for stale in gone:
                session.expunge(stale)
                del existing[stale.external_id]
            session.execute(delete(ResourceRow).where(ResourceRow.id.in_([g.id for g in gone])))
    by_external: dict[str, ResourceRow] = {}
    for record in snapshot.resources:
        row = existing.get(record.external_id)
        if row is None:
            row = ResourceRow(
                source_id=source.id,
                external_id=record.external_id,
                first_seen_at=now,
            )
            session.add(row)
        row.type = record.type
        row.name = record.name
        row.zone = record.zone
        row.attributes = dict(record.attributes)
        row.tags = list(record.tags)
        row.last_seen_at = now
        row.removed_at = None
        by_external[record.external_id] = row

    for external_id, row in existing.items():
        if external_id not in by_external and row.removed_at is None:
            row.removed_at = now
    session.flush()

    skipped = 0
    wanted: set[tuple[uuid.UUID, uuid.UUID, RelationType]] = set()
    for rel in snapshot.relations:
        a, b = by_external.get(rel.from_external_id), by_external.get(rel.to_external_id)
        if a is None or b is None:
            skipped += 1
            log.warning("source %s: relation to unknown resource skipped", source.name)
            continue
        wanted.add((a.id, b.id, rel.type))

    current = {
        (r.from_id, r.to_id, r.type): r
        for r in session.scalars(
            select(RelationRow).where(
                RelationRow.source_id == source.id,
                RelationRow.origin == RelationOrigin.DISCOVERED,
            )
        )
    }
    for key, relation in current.items():
        if key not in wanted:
            session.delete(relation)
    added = wanted - current.keys()
    if added:
        # A connector now reports an edge that was declared by hand: the reported one
        # takes its place (the declared one returns if the connector stops reporting it).
        for declared in session.scalars(
            select(RelationRow).where(
                RelationRow.origin == RelationOrigin.DECLARED,
                RelationRow.from_id.in_({a for a, _, _ in added}),
            )
        ):
            if (declared.from_id, declared.to_id, declared.type) in added:
                session.delete(declared)
        session.flush()
    for from_id, to_id, rel_type in added:
        session.add(
            RelationRow(
                source_id=source.id,
                from_id=from_id,
                to_id=to_id,
                type=rel_type,
                origin=RelationOrigin.DISCOVERED,
            )
        )
    return by_external, skipped, len(wanted)


def apply_sync(
    session: Session,
    source: SourceRow,
    snapshot: InventorySnapshot | None,
    observations: Sequence[StatusObservation] | None,
    now: datetime,
) -> SyncResult:
    """Apply one sync. ``None`` means the connector does not provide that capability:
    the corresponding stored data is left untouched."""
    validate_connector_output(snapshot, observations or [])
    if snapshot is not None:
        by_external, skipped, relations = _apply_resources(session, source, snapshot, now)
    else:
        relations = 0
        by_external, skipped = (
            {
                row.external_id: row
                for row in session.scalars(
                    select(ResourceRow).where(
                        ResourceRow.source_id == source.id, ResourceRow.removed_at.is_(None)
                    )
                )
            },
            0,
        )

    applied = 0
    if observations is not None:
        reported: set[tuple[uuid.UUID, str]] = set()
        for obs in observations:
            resource = by_external.get(obs.external_id)
            if resource is None:
                skipped += 1
                continue
            observed_at = obs.observed_at
            if observed_at > now:
                # A source clock running ahead must not extend freshness.
                if observed_at - now > CLOCK_SKEW_WARNING:
                    log.warning("source %s: observation from the future clamped", source.name)
                observed_at = now
            sample = session.get(StatusSampleRow, (resource.id, obs.signal))
            if sample is None:
                sample = StatusSampleRow(resource_id=resource.id, signal=obs.signal)
                session.add(sample)
            sample.status = obs.status
            sample.observed_at = observed_at
            sample.collected_at = now
            sample.ttl_seconds = obs.ttl_seconds
            sample.detail = obs.detail
            sample.simulated = obs.simulated
            sample.unconfirmed = obs.unconfirmed
            reported.add((resource.id, obs.signal))
            applied += 1
        # Signals the source no longer reports would otherwise linger as unknown forever.
        source_resource_ids = select(ResourceRow.id).where(ResourceRow.source_id == source.id)
        for sample in session.scalars(
            select(StatusSampleRow).where(StatusSampleRow.resource_id.in_(source_resource_ids))
        ):
            # A rehearsal's signal belongs to the console, not the source (ADR 0028).
            if (sample.resource_id, sample.signal) not in reported and (
                sample.signal != SIMULATION_SIGNAL
            ):
                session.delete(sample)

    source.last_sync_at = now
    source.last_sync_error = None
    return SyncResult(
        resources=len(by_external),
        relations=relations,
        observations=applied,
        skipped=skipped,
    )


def record_sync_failure(source: SourceRow, code: SyncErrorCode, detail: str | None = None) -> None:
    """Keep existing data; status samples age out to ``unknown`` via their TTL.
    ``detail``: a reason fit to show (TLS: OpenSSL's), stored as ``code:detail``."""
    source.last_sync_error = f"{code.value}:{detail}"[:500] if detail else code.value


def retire_unconfigured_sources(
    session: Session, configured: Collection[str], now: datetime
) -> None:
    """Resources of sources that are no longer configured must not appear as present."""
    for source in session.scalars(select(SourceRow).where(SourceRow.name.not_in(configured))):
        for row in session.scalars(
            select(ResourceRow).where(
                ResourceRow.source_id == source.id, ResourceRow.removed_at.is_(None)
            )
        ):
            row.removed_at = now


@dataclass(frozen=True, slots=True)
class DeclaredRelation:
    """A dependency declared by hand (ADR 0016), possibly into another source."""

    source: str
    """The declaring source."""
    from_external_id: str
    to_source: str
    to_external_id: str
    type: RelationType = RelationType.DEPENDS_ON
    merge: bool = False
    """The declaring resource is the target, seen by another source (a Docker host on its
    guest): shown as one resource with it (homelab test 2026-11-03)."""


def _apply_merges(session: Session, merges: dict[uuid.UUID, uuid.UUID]) -> None:
    """Mark what is shown as one resource with another; no chains (a target is never
    itself merged), and what is no longer declared is shown on its own again."""
    merges = {a: b for a, b in merges.items() if b not in merges}
    rows = session.scalars(
        select(ResourceRow).where(
            or_(ResourceRow.merged_into.is_not(None), ResourceRow.id.in_(list(merges)))
        )
    )
    for row in rows:
        target = merges.get(row.id)
        if row.merged_into != target:
            row.merged_into = target


def apply_declared_relations(session: Session, declared: Collection[DeclaredRelation]) -> int:
    """Keep the declared relations in line with the current inventory: references to
    resources that are not (or no longer) present are left out until they appear.
    Returns the number of relations in effect."""
    sources = {row.name: row.id for row in session.scalars(select(SourceRow))}
    present = {
        (row.source_id, row.external_id): row.id
        for row in session.scalars(select(ResourceRow).where(ResourceRow.removed_at.is_(None)))
    }
    wanted: dict[tuple[uuid.UUID, uuid.UUID, RelationType], uuid.UUID] = {}
    merges: dict[uuid.UUID, uuid.UUID] = {}
    for d in declared:
        owner, target = sources.get(d.source), sources.get(d.to_source)
        if owner is None or target is None:
            continue
        a = present.get((owner, d.from_external_id))
        b = present.get((target, d.to_external_id))
        if a is not None and b is not None and a != b:
            wanted.setdefault((a, b, d.type), owner)
            if d.merge:
                merges.setdefault(a, b)
    _apply_merges(session, merges)
    rows = list(session.scalars(select(RelationRow)))
    taken = {(r.from_id, r.to_id, r.type) for r in rows if r.origin != RelationOrigin.DECLARED}
    current = {(r.from_id, r.to_id, r.type): r for r in rows if r.origin == RelationOrigin.DECLARED}
    for key, row in current.items():
        if key not in wanted:
            session.delete(row)
    for key, owner in wanted.items():
        if key in current or key in taken:  # a connector already reports this edge
            continue
        from_id, to_id, rel_type = key
        session.add(
            RelationRow(
                source_id=owner,
                from_id=from_id,
                to_id=to_id,
                type=rel_type,
                origin=RelationOrigin.DECLARED,
            )
        )
    session.flush()
    return len(wanted)
