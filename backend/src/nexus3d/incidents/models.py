import uuid
from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

import nexus3d.inventory.models  # noqa: F401  (resources table for foreign keys)
from nexus3d.db import Base, UTCDateTime, str_enum
from nexus3d.domain import EventKind, IncidentState, MemberRole, Status
from nexus3d.domain.ids import uuid7


class IncidentRow(Base):
    __tablename__ = "incidents"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    title: Mapped[str] = mapped_column(String(255))
    state: Mapped[IncidentState] = mapped_column(str_enum(IncidentState))
    severity: Mapped[Status] = mapped_column(str_enum(Status))
    """Worst status reached while open (``down`` or ``degraded``)."""
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    """Opened while a fault simulation was active."""
    opened_at: Mapped[datetime] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    cause: Mapped[str | None] = mapped_column(String(32))
    """Set when the cause is known without topology: ``observer`` when Nexus3d itself
    was cut off (ADR 0029 addendum). Such an incident is kept apart from grouping."""


class IncidentMemberRow(Base):
    __tablename__ = "incident_members"

    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), primary_key=True
    )
    resource_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("resources.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[MemberRole] = mapped_column(str_enum(MemberRole))
    status: Mapped[Status] = mapped_column(str_enum(Status))
    """Latest effective status of the resource while the incident was open."""
    joined_at: Mapped[datetime] = mapped_column(UTCDateTime)


class EventRow(Base):
    __tablename__ = "events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    at: Mapped[datetime] = mapped_column(UTCDateTime)
    kind: Mapped[EventKind] = mapped_column(str_enum(EventKind))
    resource_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("resources.id", ondelete="SET NULL")
    )
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="SET NULL")
    )
    from_status: Mapped[Status | None] = mapped_column(str_enum(Status))
    to_status: Mapped[Status | None] = mapped_column(str_enum(Status))
    detail: Mapped[str | None] = mapped_column(String(500))
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)


Index("ix_events_at", EventRow.at)
Index("ix_incident_members_resource_id", IncidentMemberRow.resource_id)
