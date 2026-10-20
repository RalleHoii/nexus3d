"""Persistent inventory: sources, resources, relations and latest status per signal."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, Enum, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from nexus3d.db import Base, UTCDateTime
from nexus3d.domain import RelationOrigin, RelationType, ResourceType, Status
from nexus3d.domain.ids import uuid7


def _enum[E: StrEnum](enum: type[E]) -> Enum:
    # Store enum values (not names) as plain strings, validated on write.
    return Enum(
        enum,
        native_enum=False,
        create_constraint=False,
        length=32,
        values_callable=lambda members: [m.value for m in members],
        validate_strings=True,
    )


class SourceRow(Base):
    __tablename__ = "sources"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    kind: Mapped[str] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_sync_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_sync_error: Mapped[str | None] = mapped_column(String(500))


class ResourceRow(Base):
    __tablename__ = "resources"
    __table_args__ = (UniqueConstraint("source_id", "external_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    external_id: Mapped[str] = mapped_column(String(255))
    type: Mapped[ResourceType] = mapped_column(_enum(ResourceType))
    name: Mapped[str] = mapped_column(String(255))
    zone: Mapped[str | None] = mapped_column(String(255))
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)
    removed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """Set when the resource was missing from the latest sync of its source."""


class RelationRow(Base):
    __tablename__ = "relations"
    __table_args__ = (UniqueConstraint("from_id", "to_id", "type"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    from_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("resources.id", ondelete="CASCADE"))
    to_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("resources.id", ondelete="CASCADE"))
    type: Mapped[RelationType] = mapped_column(_enum(RelationType))
    origin: Mapped[RelationOrigin] = mapped_column(_enum(RelationOrigin))


class StatusSampleRow(Base):
    """Latest observation per resource and signal (no time series, ADR 0003)."""

    __tablename__ = "status_samples"

    resource_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("resources.id", ondelete="CASCADE"), primary_key=True
    )
    signal: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[Status] = mapped_column(_enum(Status))
    observed_at: Mapped[datetime] = mapped_column(UTCDateTime)
    collected_at: Mapped[datetime] = mapped_column(UTCDateTime)
    ttl_seconds: Mapped[int]
    detail: Mapped[str | None] = mapped_column(String(500))


Index("ix_relations_to_id", RelationRow.to_id)
