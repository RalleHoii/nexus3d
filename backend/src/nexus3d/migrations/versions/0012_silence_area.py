"""alert silences: the area of whoever set them (ADR 0023 review)

Revision ID: 0012
Revises: 0011
Create Date: 2026-10-22 22:00:00.000000

Silences set before this version count as set by someone who sees everything.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("alert_silences") as batch:
        batch.add_column(sa.Column("area", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("alert_silences") as batch:
        batch.drop_column("area")
