import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

import nexus3d.inventory.models  # noqa: F401  (resources table)
from nexus3d.db import Base, UTCDateTime, str_enum
from nexus3d.domain import Status
from nexus3d.domain.ids import uuid7


class ChannelKind(StrEnum):
    EMAIL = "email"
    DISCORD = "discord"
    SLACK = "slack"
    TELEGRAM = "telegram"
    NTFY = "ntfy"
    GOTIFY = "gotify"


class Trigger(StrEnum):
    INCIDENT = "incident"
    """An open incident with a failing member in the rule's scope."""
    SOURCE = "source"
    """A source that cannot be read."""
    CERTIFICATE = "certificate"
    """A certificate in the scope that expires soon or has expired."""


class AlertState(StrEnum):
    PENDING = "pending"
    """The condition holds, the rule's delay has not passed yet."""
    FIRING = "firing"
    RESOLVED = "resolved"


class MessageKind(StrEnum):
    FIRING = "firing"
    WORSE = "worse"
    REPEAT = "repeat"
    RESOLVED = "resolved"
    TEST = "test"


class DeliveryState(StrEnum):
    QUEUED = "queued"
    SENT = "sent"
    FAILED = "failed"


class ChannelRow(Base):
    __tablename__ = "alert_channels"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[ChannelKind] = mapped_column(str_enum(ChannelKind))
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    """What is not secret: SMTP host, port, TLS, sender, recipients; Telegram chat id."""
    secret: Mapped[str | None] = mapped_column(Text)
    """Sealed (ADR 0022): webhook URL, bot token or SMTP password. Never returned."""
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)


class RuleRow(Base):
    __tablename__ = "alert_rules"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    trigger: Mapped[Trigger] = mapped_column(str_enum(Trigger))
    scope: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    """``{"kind": "all" | "zones" | "resources" | "tags", "values": [...]}``."""
    channel_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    delay_seconds: Mapped[int] = mapped_column(Integer, default=120)
    repeat_minutes: Mapped[int] = mapped_column(Integer, default=0)
    """0: no repeats."""
    notify_resolved: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)


class AlertRow(Base):
    __tablename__ = "alerts"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    rule_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("alert_rules.id", ondelete="CASCADE"))
    key: Mapped[str] = mapped_column(String(100))
    """What it is about: ``incident:<id>``, ``source:<id>``, ``certificate:<id>``."""
    state: Mapped[AlertState] = mapped_column(str_enum(AlertState))
    title: Mapped[str] = mapped_column(String(255))
    severity: Mapped[Status] = mapped_column(str_enum(Status))
    zones: Mapped[list[str] | None] = mapped_column(JSON)
    """Zones of the resources involved; None when one has no zone or it concerns a
    source: then only users who see everything see the alert (ADR 0020)."""
    resource_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    """The resources a silence is matched against."""
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime)
    fired_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    silenced: Mapped[bool] = mapped_column(Boolean, default=False)
    """A silence covers it at the last evaluation."""
    notified: Mapped[bool] = mapped_column(Boolean, default=False)
    """A firing message went out (silenced alerts have none until the silence ends)."""
    last_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    acknowledged_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    acknowledged_by: Mapped[str | None] = mapped_column(String(64))


class DeliveryRow(Base):
    __tablename__ = "alert_deliveries"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    alert_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("alerts.id", ondelete="CASCADE"))
    """None for a test message."""
    channel_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("alert_channels.id", ondelete="CASCADE")
    )
    kind: Mapped[MessageKind] = mapped_column(str_enum(MessageKind))
    state: Mapped[DeliveryState] = mapped_column(str_enum(DeliveryState))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(64))
    """A code (``timeout``, ``http_401``, ``smtp_auth``…), never the receiver's answer."""
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    next_attempt_at: Mapped[datetime] = mapped_column(UTCDateTime)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class SilenceRow(Base):
    __tablename__ = "alert_silences"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    zone: Mapped[str | None] = mapped_column(String(100))
    resource_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("resources.id", ondelete="CASCADE")
    )
    reason: Mapped[str] = mapped_column(String(200))
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime)
    ends_at: Mapped[datetime] = mapped_column(UTCDateTime)
    created_by: Mapped[str] = mapped_column(String(64))
    area: Mapped[list[str] | None] = mapped_column(JSON)
    """Zones of whoever set it (ADR 0020); None: everything. It mutes only alerts that
    lie wholly within them."""
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    ended_by: Mapped[str | None] = mapped_column(String(64))


Index("ix_alerts_rule_state", AlertRow.rule_id, AlertRow.state)
Index("ix_alert_deliveries_state", DeliveryRow.state, DeliveryRow.next_attempt_at)
