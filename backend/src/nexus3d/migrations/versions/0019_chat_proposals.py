"""chat_messages.proposal_id and proposals.shown: an answer that proposes changes, and
the preview kept to show it again (ADR 0026, ADR 0024)

Revision ID: 0019
Revises: 0018
Create Date: 2026-10-23 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("proposals") as batch:
        batch.add_column(sa.Column("shown", sa.JSON(), nullable=False, server_default="[]"))
    with op.batch_alter_table("chat_messages") as batch:
        batch.add_column(sa.Column("proposal_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key(
            "fk_chat_messages_proposal_id",
            "proposals",
            ["proposal_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("proposals") as batch:
        batch.drop_column("shown")
    with op.batch_alter_table("chat_messages") as batch:
        batch.drop_constraint("fk_chat_messages_proposal_id", type_="foreignkey")
        batch.drop_column("proposal_id")
