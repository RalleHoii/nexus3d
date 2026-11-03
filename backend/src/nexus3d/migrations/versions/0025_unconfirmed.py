"""status_samples.unconfirmed: a failure that is not confirmed yet (ADR 0029 addendum)

Revision ID: 0025
Revises: 0024
Create Date: 2026-11-03 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("status_samples") as batch:
        batch.add_column(
            sa.Column("unconfirmed", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table("status_samples") as batch:
        batch.drop_column("unconfirmed")
