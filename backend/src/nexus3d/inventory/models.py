"""Persistent inventory: sources, resources, relations and latest status per signal."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from nexus3d.db import Base, UTCDateTime, str_enum
from nexus3d.domain import RelationOrigin, RelationType, ResourceType, Status
from nexus3d.domain.ids import uuid7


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
    type: Mapped[ResourceType] = mapped_column(str_enum(ResourceType))
    name: Mapped[str] = mapped_column(String(255))
    zone: Mapped[str | None] = mapped_column(String(255))
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)
    removed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """Set when the resource was missing from the latest sync of its source."""
    last_status: Mapped[Status | None] = mapped_column(str_enum(Status))
    """Effective status at the last incident evaluation (for change detection)."""
    last_simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    merged_into: Mapped[uuid.UUID | None] = mapped_column(default=None)
    """The resource this one is shown as (a Docker host on its Proxmox guest, homelab
    test 2026-11-03): left out of the views, its signals and details shown on that one.
    Set from the declared ``runs_on`` after each sync; cleared when it is undone."""
    """Whether that status was based on simulated data."""
    failing_since: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """When the resource last entered ``degraded``/``down``; None while not failing."""


class RelationRow(Base):
    __tablename__ = "relations"
    __table_args__ = (UniqueConstraint("from_id", "to_id", "type"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    from_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("resources.id", ondelete="CASCADE"))
    to_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("resources.id", ondelete="CASCADE"))
    type: Mapped[RelationType] = mapped_column(str_enum(RelationType))
    origin: Mapped[RelationOrigin] = mapped_column(str_enum(RelationOrigin))


class StatusSampleRow(Base):
    """Latest observation per resource and signal (no time series, ADR 0003)."""

    __tablename__ = "status_samples"

    resource_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("resources.id", ondelete="CASCADE"), primary_key=True
    )
    signal: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[Status] = mapped_column(str_enum(Status))
    observed_at: Mapped[datetime] = mapped_column(UTCDateTime)
    collected_at: Mapped[datetime] = mapped_column(UTCDateTime)
    ttl_seconds: Mapped[int]
    detail: Mapped[str | None] = mapped_column(String(500))
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    unconfirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    """A failure not confirmed yet (ADR 0029 addendum)."""


Index("ix_relations_to_id", RelationRow.to_id)
