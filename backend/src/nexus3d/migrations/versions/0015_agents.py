"""agents: credentials of servers read through a Nexus3d agent (ADR 0025)

Revision ID: 0015
Revises: 0014
Create Date: 2026-10-23 02:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import nexus3d.db

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=100), nullable=False),
        sa.Column("public_key", sa.String(length=64), nullable=True),
        sa.Column("token_hash", sa.String(length=64), nullable=True),
        sa.Column("token_expires_at", nexus3d.db.UTCDateTime(), nullable=True),
        sa.Column("created_at", nexus3d.db.UTCDateTime(), nullable=False),
        sa.Column("enrolled_at", nexus3d.db.UTCDateTime(), nullable=True),
        sa.Column("revoked_at", nexus3d.db.UTCDateTime(), nullable=True),
        sa.Column("last_seen_at", nexus3d.db.UTCDateTime(), nullable=True),
        sa.Column("version", sa.String(length=40), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source"),
        sa.UniqueConstraint("token_hash"),
    )


def downgrade() -> None:
    op.drop_table("agents")
