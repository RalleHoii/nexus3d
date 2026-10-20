"""Apply connector results to the stored inventory."""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus3d.connectors.base import InventorySnapshot, StatusObservation
from nexus3d.domain import RelationOrigin, RelationType
from nexus3d.inventory.models import RelationRow, ResourceRow, SourceRow, StatusSampleRow

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SyncResult:
    resources: int
    relations: int
    observations: int
    skipped: int
    """Relations or observations referencing unknown resources."""


def ensure_source(session: Session, name: str, kind: str, now: datetime) -> SourceRow:
    source = session.scalar(select(SourceRow).where(SourceRow.name == name))
    if source is None:
        source = SourceRow(name=name, kind=kind, created_at=now)
        session.add(source)
        session.flush()
    return source


def apply_sync(
    session: Session,
    source: SourceRow,
    snapshot: InventorySnapshot,
    observations: Sequence[StatusObservation],
    now: datetime,
) -> SyncResult:
    existing = {
        row.external_id: row
        for row in session.scalars(select(ResourceRow).where(ResourceRow.source_id == source.id))
    }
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
    for from_id, to_id, rel_type in wanted - current.keys():
        session.add(
            RelationRow(
                source_id=source.id,
                from_id=from_id,
                to_id=to_id,
                type=rel_type,
                origin=RelationOrigin.DISCOVERED,
            )
        )

    applied = 0
    for obs in observations:
        resource = by_external.get(obs.external_id)
        if resource is None:
            skipped += 1
            continue
        sample = session.get(StatusSampleRow, (resource.id, obs.signal))
        if sample is None:
            sample = StatusSampleRow(resource_id=resource.id, signal=obs.signal)
            session.add(sample)
        sample.status = obs.status
        sample.observed_at = obs.observed_at
        sample.collected_at = now
        sample.ttl_seconds = obs.ttl_seconds
        sample.detail = obs.detail
        applied += 1

    source.last_sync_at = now
    source.last_sync_error = None
    return SyncResult(
        resources=len(by_external),
        relations=len(wanted),
        observations=applied,
        skipped=skipped,
    )


def record_sync_failure(session: Session, source: SourceRow, error: str) -> None:
    """Keep existing data; status samples age out to ``unknown`` via their TTL."""
    source.last_sync_error = error[:500]
