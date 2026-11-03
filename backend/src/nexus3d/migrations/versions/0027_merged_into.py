"""resources.merged_into: a Docker host shown as one resource with its guest

Existing installs with a ``runs_on`` are merged by the first evaluation after the
update; ``merged: false`` on the source undoes it (homelab test 2026-11-03).

Revision ID: 0027
Revises: 0026
Create Date: 2026-11-03 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("resources") as batch:
        batch.add_column(sa.Column("merged_into", sa.Uuid(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("resources") as batch:
        batch.drop_column("merged_into")
