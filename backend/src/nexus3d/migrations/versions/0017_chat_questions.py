"""chat_questions: the day's questions per account, kept when conversations go (ADR 0026)

Revision ID: 0017
Revises: 0016
Create Date: 2026-10-23 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import nexus3d.db

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "chat_questions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("at", nexus3d.db.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_chat_questions_user_at", "chat_questions", ["user_id", "at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_chat_questions_user_at", table_name="chat_questions")
    op.drop_table("chat_questions")
