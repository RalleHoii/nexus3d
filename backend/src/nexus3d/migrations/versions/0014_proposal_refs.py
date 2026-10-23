"""proposals: references and fingerprint of the preview, budget states (ADR 0024)

Revision ID: 0014
Revises: 0013
Create Date: 2026-10-23 01:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("proposals") as batch:
        batch.add_column(sa.Column("refs", sa.JSON(), nullable=False, server_default="{}"))
        batch.add_column(
            sa.Column("fingerprint", sa.String(length=64), nullable=False, server_default="")
        )
    # The state is stored as text (no native enum): "asking" and "failed" need no change.


def downgrade() -> None:
    with op.batch_alter_table("proposals") as batch:
        batch.drop_column("fingerprint")
        batch.drop_column("refs")
