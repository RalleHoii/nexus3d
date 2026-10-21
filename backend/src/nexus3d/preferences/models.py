from datetime import datetime

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from nexus3d.db import Base, UTCDateTime


class SettingRow(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    """JSON document, or the plain value of a secret."""
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)
