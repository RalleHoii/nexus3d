import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, Integer, String, Text, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from nexus3d.db import Base, UTCDateTime, str_enum
from nexus3d.domain.ids import uuid7


class ProposalState(StrEnum):
    ASKING = "asking"
    """Counted against the daily budget while the model answers."""
    FAILED = "failed"
    OPEN = "open"
    APPLIED = "applied"
    UNDONE = "undone"


class ProposalRow(Base):
    __tablename__ = "proposals"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    description: Mapped[str] = mapped_column(Text)
    operations: Mapped[list[Any]] = mapped_column(JSON, default=list)
    """What the model answered (only the known fields of each operation)."""
    accepted: Mapped[list[bool]] = mapped_column(JSON, default=list)
    """Which operations the preview accepted: applying needs the same result."""
    notes: Mapped[list[str]] = mapped_column(JSON, default=list)
    state: Mapped[ProposalState] = mapped_column(str_enum(ProposalState))
    model: Mapped[str] = mapped_column(String(200))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    refs: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    """The model's references: ``r1`` -> ``<source>/<external id>``, so applying
    resolves them to the resources the preview named."""
    fingerprint: Mapped[str] = mapped_column(String(64), default="")
    """What the preview showed and would write; applying needs the same."""
    applied_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    added: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    """What applying added or changed, for Undo."""
    shown: Mapped[list[Any]] = mapped_column(JSON, default=list)
    """The preview as it was shown (operation, label, accepted, reason, notes), so the
    proposal can be shown again later, e.g. in the chat."""


Index("ix_proposals_user_created", ProposalRow.user_id, ProposalRow.created_at)


def recover_proposals(session: Session) -> int:
    """Proposals left "asking" by a restart: failed (they still count for the day)."""
    done = session.execute(
        update(ProposalRow)
        .where(ProposalRow.state == ProposalState.ASKING)
        .values(state=ProposalState.FAILED)
    )
    return int(getattr(done, "rowcount", 0) or 0)
