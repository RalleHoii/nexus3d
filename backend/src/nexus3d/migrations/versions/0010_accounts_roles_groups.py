"""accounts: roles, groups, invitations, second factors, session details, run scope

Revision ID: 0010
Revises: 0009
Create Date: 2026-10-22 08:00:00.000000

Existing accounts become admins (ADR 0020). Sessions of the previous version are
ended: they have no public id yet, so signing in once more is simpler than inventing
one for each.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import nexus3d.db

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ROLE = sa.Enum(
    "viewer",
    "operator",
    "admin",
    name="role",
    native_enum=False,
    create_constraint=False,
    length=32,
)


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("role", _ROLE, nullable=False, server_default="admin"))
        batch.add_column(sa.Column("disabled_at", nexus3d.db.UTCDateTime(), nullable=True))
        batch.add_column(sa.Column("password_changed_at", nexus3d.db.UTCDateTime(), nullable=True))
        batch.add_column(sa.Column("totp_secret", sa.String(length=300), nullable=True))
        batch.add_column(sa.Column("totp_enabled_at", nexus3d.db.UTCDateTime(), nullable=True))
        batch.add_column(sa.Column("totp_last_step", sa.Integer(), nullable=True))

    op.execute("DELETE FROM sessions")
    with op.batch_alter_table("sessions") as batch:
        batch.add_column(sa.Column("id", sa.Uuid(), nullable=False))
        batch.add_column(sa.Column("last_seen_at", nexus3d.db.UTCDateTime(), nullable=True))
        batch.add_column(sa.Column("client", sa.String(length=100), nullable=True))
        batch.add_column(sa.Column("user_agent", sa.String(length=200), nullable=True))
        batch.add_column(
            sa.Column("pending_mfa", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.add_column(sa.Column("challenge", sa.String(length=200), nullable=True))
        batch.create_unique_constraint("uq_sessions_id", ["id"])

    op.create_table(
        "groups",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("all_zones", sa.Boolean(), nullable=False),
        sa.Column("zones", sa.JSON(), nullable=False),
        sa.Column("created_at", nexus3d.db.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_table(
        "user_groups",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "group_id"),
    )
    op.create_table(
        "invitations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("role", _ROLE, nullable=False),
        sa.Column("group_ids", sa.JSON(), nullable=False),
        sa.Column("note", sa.String(length=100), nullable=True),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", nexus3d.db.UTCDateTime(), nullable=False),
        sa.Column("expires_at", nexus3d.db.UTCDateTime(), nullable=False),
        sa.Column("used_at", nexus3d.db.UTCDateTime(), nullable=True),
        sa.Column("used_by", sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_table(
        "recovery_codes",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("used_at", nexus3d.db.UTCDateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "code_hash"),
    )
    op.create_table(
        "passkeys",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("credential_id", sa.LargeBinary(length=1024), nullable=False),
        sa.Column("public_key", sa.LargeBinary(length=2048), nullable=False),
        sa.Column("sign_count", sa.Integer(), nullable=False),
        sa.Column("transports", sa.JSON(), nullable=False),
        sa.Column("data", sa.JSON(), nullable=True),
        sa.Column("created_at", nexus3d.db.UTCDateTime(), nullable=False),
        sa.Column("last_used_at", nexus3d.db.UTCDateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("credential_id"),
    )
    with op.batch_alter_table("diagnosis_runs") as batch:
        batch.add_column(sa.Column("area", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("diagnosis_runs") as batch:
        batch.drop_column("area")
    op.drop_table("passkeys")
    op.drop_table("recovery_codes")
    op.drop_table("invitations")
    op.drop_table("user_groups")
    op.drop_table("groups")
    op.execute("DELETE FROM sessions")
    with op.batch_alter_table("sessions") as batch:
        batch.drop_constraint("uq_sessions_id", type_="unique")
        for column in ("challenge", "pending_mfa", "user_agent", "client", "last_seen_at", "id"):
            batch.drop_column(column)
    with op.batch_alter_table("users") as batch:
        for column in (
            "totp_last_step",
            "totp_enabled_at",
            "totp_secret",
            "password_changed_at",
            "disabled_at",
            "role",
        ):
            batch.drop_column(column)
