import uuid
from datetime import datetime

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from nexus3d.db import Base, UTCDateTime
from nexus3d.domain.ids import uuid7


class AgentRow(Base):
    """The credentials of one server; its source (name, zone) is in the settings."""

    __tablename__ = "agents"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    """The server id the agent signs with."""
    source: Mapped[str] = mapped_column(String(100), unique=True)
    public_key: Mapped[str | None] = mapped_column(String(64))
    """Ed25519, base64; None until enrolled and after revoking."""
    token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    """SHA-256 of the one-time join token, while one is open."""
    token_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    enrolled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    version: Mapped[str | None] = mapped_column(String(40))
    """The agent's version, as it reports it."""
