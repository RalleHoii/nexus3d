"""chats: conversations with the AI assistant (ADR 0026)

Revision ID: 0016
Revises: 0015
Create Date: 2026-10-23 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import nexus3d.db

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _enum(name: str, *values: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=False, length=32)


def upgrade() -> None:
    op.create_table(
        "chats",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", nexus3d.db.UTCDateTime(), nullable=False),
        sa.Column("updated_at", nexus3d.db.UTCDateTime(), nullable=False),
        sa.Column("title", sa.String(length=80), nullable=False),
        sa.Column("refs", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_chats_user_updated", "chats", ["user_id", "updated_at"], unique=False)
    op.create_table(
        "chat_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("chat_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("at", nexus3d.db.UTCDateTime(), nullable=False),
        sa.Column("role", _enum("messagerole", "user", "assistant"), nullable=False),
        sa.Column("state", _enum("messagestate", "thinking", "done", "failed"), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("failure", sa.String(length=32), nullable=True),
        sa.Column("resources", sa.JSON(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("cited", sa.JSON(), nullable=False),
        sa.Column("follow_ups", sa.JSON(), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("tool_calls", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["chat_id"], ["chats.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_chat_messages_chat_at", "chat_messages", ["chat_id", "at"], unique=False)
    op.create_index("ix_chat_messages_user_at", "chat_messages", ["user_id", "at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_chat_messages_user_at", table_name="chat_messages")
    op.drop_index("ix_chat_messages_chat_at", table_name="chat_messages")
    op.drop_table("chat_messages")
    op.drop_index("ix_chats_user_updated", table_name="chats")
    op.drop_table("chats")
