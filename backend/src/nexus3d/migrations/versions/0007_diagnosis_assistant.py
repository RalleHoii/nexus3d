"""diagnosis assistant usage

Revision ID: 0007
Revises: 0006
Create Date: 2026-10-21 00:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COUNTERS = ("assistant_turns", "assistant_input_tokens", "assistant_output_tokens")


def upgrade() -> None:
    with op.batch_alter_table("diagnosis_runs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("assistant", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("assistant_model", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("assistant_failure", sa.String(length=50), nullable=True))
        for name in _COUNTERS:
            batch_op.add_column(sa.Column(name, sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("diagnosis_runs", schema=None) as batch_op:
        for name in (*reversed(_COUNTERS), "assistant_failure", "assistant_model", "assistant"):
            batch_op.drop_column(name)
