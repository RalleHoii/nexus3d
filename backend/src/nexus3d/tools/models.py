import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from nexus3d.db import Base, UTCDateTime, str_enum
from nexus3d.domain import ToolOutcome
from nexus3d.domain.ids import uuid7


class ToolCallRow(Base):
    """Every attempted tool call, allowed or not."""

    __tablename__ = "tool_calls"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    run_id: Mapped[uuid.UUID] = mapped_column()
    tool: Mapped[str] = mapped_column(String(64))
    arguments: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    """Validated arguments only; rejected raw input is not stored."""
    outcome: Mapped[ToolOutcome] = mapped_column(str_enum(ToolOutcome))
    error: Mapped[str | None] = mapped_column(String(200))
    started_at: Mapped[datetime] = mapped_column(UTCDateTime)
    duration_ms: Mapped[int]
    evidence_id: Mapped[uuid.UUID | None] = mapped_column()


class EvidenceRow(Base):
    """Immutable result of a successful tool call. Never updated."""

    __tablename__ = "evidence"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    run_id: Mapped[uuid.UUID] = mapped_column()
    tool_call_id: Mapped[uuid.UUID] = mapped_column()
    tool: Mapped[str] = mapped_column(String(64))
    resource_id: Mapped[uuid.UUID] = mapped_column()
    source: Mapped[str] = mapped_column(String(100))
    observed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    """Newest observation time inside the content, as reported by the source."""
    collected_at: Mapped[datetime] = mapped_column(UTCDateTime)
    content: Mapped[dict[str, Any]] = mapped_column(JSON)
    content_sha256: Mapped[str] = mapped_column(String(64))
    truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    redactions: Mapped[int] = mapped_column(default=0)


Index("ix_tool_calls_run_id", ToolCallRow.run_id)
Index("ix_evidence_run_id", EvidenceRow.run_id)
