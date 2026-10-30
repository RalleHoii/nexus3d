"""Browsers that receive push notifications (ADR 0034)."""

import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from nexus3d.db import Base, UTCDateTime
from nexus3d.domain.ids import uuid7


class PushSubscriptionRow(Base):
    __tablename__ = "push_subscriptions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    endpoint: Mapped[str] = mapped_column(String(1000), unique=True)
    """The browser's push service address (only known services are accepted)."""
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    session_id: Mapped[uuid.UUID | None] = mapped_column(default=None)
    """The sign-in that subscribed it: signing out removes it, so the next person on a
    shared browser does not receive the previous one's incidents."""
