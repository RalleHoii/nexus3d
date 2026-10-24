"""status_history and load_history: availability and load over time (ADR 0030)

Revision ID: 0020
Revises: 0019
Create Date: 2026-10-24 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "status_history",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "resource_id",
            sa.Uuid(),
            sa.ForeignKey("resources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("at", sa.DateTime(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("simulated", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_status_history_resource_at", "status_history", ["resource_id", "at"])
    op.create_table(
        "load_history",
        sa.Column(
            "resource_id",
            sa.Uuid(),
            sa.ForeignKey("resources.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("bucket", sa.DateTime(), primary_key=True),
        sa.Column("cpu_sum", sa.Float(), nullable=False),
        sa.Column("cpu_count", sa.Integer(), nullable=False),
        sa.Column("cpus", sa.Integer(), nullable=True),
        sa.Column("memory_sum", sa.Float(), nullable=False),
        sa.Column("memory_count", sa.Integer(), nullable=False),
        sa.Column("memory_limit", sa.Float(), nullable=True),
    )
    op.create_index("ix_load_history_bucket", "load_history", ["bucket"])


def downgrade() -> None:
    op.drop_index("ix_load_history_bucket", "load_history")
    op.drop_table("load_history")
    op.drop_index("ix_status_history_resource_at", "status_history")
    op.drop_table("status_history")
