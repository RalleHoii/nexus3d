import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from nexus3d.db import Base, UTCDateTime, str_enum
from nexus3d.domain import RunState, TargetKind, Verdict
from nexus3d.domain.ids import uuid7


class DiagnosisRunRow(Base):
    __tablename__ = "diagnosis_runs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    target_kind: Mapped[TargetKind] = mapped_column(str_enum(TargetKind))
    target_id: Mapped[uuid.UUID] = mapped_column()
    target_name: Mapped[str] = mapped_column(String(255))
    state: Mapped[RunState] = mapped_column(str_enum(RunState))
    verdict: Mapped[Verdict | None] = mapped_column(str_enum(Verdict))
    failure: Mapped[str | None] = mapped_column(String(200))
    """Why the run failed (a code, never raw error text)."""
    requested_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    tool_calls: Mapped[int] = mapped_column(default=0)
    report: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    area: Mapped[list[str] | None] = mapped_column(JSON)
    """Zones of the user who started it; None: everything (ADR 0020). The run examined
    and named only resources of these zones, so it is shown only to users who see them."""
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    """Some evidence came from a fault simulation."""
    assistant: Mapped[str | None] = mapped_column(String(200))
    """``provider:model`` when the AI stage was used, else None (rule-based only)."""
    assistant_model: Mapped[str | None] = mapped_column(String(200))
    """The model that actually answered (may differ after a server-side fallback)."""
    assistant_failure: Mapped[str | None] = mapped_column(String(50))
    assistant_turns: Mapped[int] = mapped_column(default=0)
    assistant_input_tokens: Mapped[int] = mapped_column(default=0)
    assistant_output_tokens: Mapped[int] = mapped_column(default=0)


Index("ix_diagnosis_runs_target_id", DiagnosisRunRow.target_id)
