"""audit_log + role_permissions tables (Roles & permissions, Audit log)

Revision ID: d8e52a1c9f04
Revises: c3a91f7d2b48
Create Date: 2026-12-24

Idempotent: the tables may already exist via create_all on a local
run against an older database. Run through `python -m app.migrate`
so a verified backup is taken first.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d8e52a1c9f04"
down_revision: str | None = "c3a91f7d2b48"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = inspector.get_table_names()
    if "role_permissions" not in tables:
        op.create_table(
            "role_permissions",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("role", sa.String(50), nullable=False),
            sa.Column("capability_id", sa.String(100), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False),
            sa.Column("updated_by", sa.String(100), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.CheckConstraint(
                "role IN ('admin','operator')", name="ck_role_permission_role"
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("role", "capability_id", name="uq_role_permission"),
        )
        op.create_index("ix_role_permissions_role", "role_permissions", ["role"])
        op.create_index(
            "ix_role_permissions_capability_id",
            "role_permissions",
            ["capability_id"],
        )
    if "audit_log" not in tables:
        op.create_table(
            "audit_log",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("actor_id", sa.Integer(), nullable=True),
            sa.Column("actor_username", sa.String(100), nullable=False),
            sa.Column("actor_role", sa.String(50), nullable=True),
            sa.Column("action", sa.String(100), nullable=False),
            sa.Column("entity_type", sa.String(50), nullable=False),
            sa.Column("entity_id", sa.String(100), nullable=True),
            sa.Column("summary", sa.String(1000), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        for column in (
            "actor_id",
            "actor_username",
            "action",
            "entity_type",
            "created_at",
        ):
            op.create_index(f"ix_audit_log_{column}", "audit_log", [column])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = inspector.get_table_names()
    if "audit_log" in tables:
        op.drop_table("audit_log")
    if "role_permissions" in tables:
        op.drop_table("role_permissions")
