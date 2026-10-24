import uuid
from datetime import datetime

from sqlalchemy import Boolean, Float, ForeignKey, Index, Integer
from sqlalchemy.orm import Mapped, mapped_column

import nexus3d.inventory.models  # noqa: F401  (resources table for foreign keys)
from nexus3d.db import Base, UTCDateTime, str_enum
from nexus3d.domain import Status
from nexus3d.domain.ids import uuid7


class StatusChangeRow(Base):
    """A resource's status from ``at`` on, until its next row (ADR 0030)."""

    __tablename__ = "status_history"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid7)
    resource_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("resources.id", ondelete="CASCADE"))
    at: Mapped[datetime] = mapped_column(UTCDateTime)
    status: Mapped[Status] = mapped_column(str_enum(Status))
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    """Caused by a simulation or rehearsal: not counted in availability."""


class LoadSampleRow(Base):
    """A resource's load in one five-minute step: sums and counts, so readings that
    arrive during the step are averaged."""

    __tablename__ = "load_history"

    resource_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("resources.id", ondelete="CASCADE"), primary_key=True
    )
    bucket: Mapped[datetime] = mapped_column(UTCDateTime, primary_key=True)
    cpu_sum: Mapped[float] = mapped_column(Float, default=0.0)
    cpu_count: Mapped[int] = mapped_column(Integer, default=0)
    cpus: Mapped[int | None] = mapped_column(Integer)
    memory_sum: Mapped[float] = mapped_column(Float, default=0.0)
    memory_count: Mapped[int] = mapped_column(Integer, default=0)
    memory_limit: Mapped[float | None] = mapped_column(Float)


Index("ix_status_history_resource_at", StatusChangeRow.resource_id, StatusChangeRow.at)
Index("ix_load_history_bucket", LoadSampleRow.bucket)
