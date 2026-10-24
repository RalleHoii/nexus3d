import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from nexus3d.db import Base, UTCDateTime, str_enum
from nexus3d.domain import AuditAction, AuditOutcome
from nexus3d.domain.ids import uuid7


class AuditEventRow(Base):
    """Never updated; deleted only by retention after the kept time (ADR 0030)."""

    __tablename__ = "audit_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    at: Mapped[datetime] = mapped_column(UTCDateTime)
    actor: Mapped[str] = mapped_column(String(100))
    """Username, or ``system`` for automatic actions."""
    action: Mapped[AuditAction] = mapped_column(str_enum(AuditAction))
    outcome: Mapped[AuditOutcome] = mapped_column(str_enum(AuditOutcome))
    run_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    """Diagnosis run, if any (no foreign key: the log outlives what it describes)."""
    detail: Mapped[str | None] = mapped_column(String(1000))
    data: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    """Structured context (e.g. validated tool arguments). Never secrets."""


Index("ix_audit_events_at", AuditEventRow.at)
