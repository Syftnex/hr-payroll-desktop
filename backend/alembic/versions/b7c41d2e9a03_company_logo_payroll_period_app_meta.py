"""company logo, payroll period, app_meta (FR-CMP-001, FR-DATA-003)

Revision ID: b7c41d2e9a03
Revises: 88058228c3d2
Create Date: 2026-12-23

Idempotent: columns/table may already exist via create_all or the
additive compatibility shim (app.db.compat) on older databases.
Run through `python -m app.migrate` so a verified backup is taken first.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b7c41d2e9a03"
down_revision: str | None = "88058228c3d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = inspector.get_table_names()
    if "companies" in tables:
        columns = {c["name"] for c in inspector.get_columns("companies")}
        if "logo_path" not in columns:
            op.add_column(
                "companies", sa.Column("logo_path", sa.String(500), nullable=True)
            )
        if "logo_content_type" not in columns:
            op.add_column(
                "companies",
                sa.Column("logo_content_type", sa.String(100), nullable=True),
            )
        if "payroll_period" not in columns:
            op.add_column(
                "companies",
                sa.Column(
                    "payroll_period",
                    sa.String(20),
                    nullable=False,
                    server_default="monthly",
                ),
            )
    if "payroll_runs" in tables:
        run_columns = {c["name"] for c in inspector.get_columns("payroll_runs")}
        if "currency" not in run_columns:
            op.add_column(
                "payroll_runs",
                sa.Column(
                    "currency", sa.String(10), nullable=False, server_default="PKR"
                ),
            )
    if "app_meta" not in tables:
        op.create_table(
            "app_meta",
            sa.Column("key", sa.String(100), nullable=False),
            sa.Column("value", sa.Text(), nullable=False),
            sa.PrimaryKeyConstraint("key"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "app_meta" in inspector.get_table_names():
        op.drop_table("app_meta")
    if "payroll_runs" in inspector.get_table_names():
        run_columns = {c["name"] for c in inspector.get_columns("payroll_runs")}
        if "currency" in run_columns:
            op.drop_column("payroll_runs", "currency")
    if "companies" in inspector.get_table_names():
        columns = {c["name"] for c in inspector.get_columns("companies")}
        for name in ("payroll_period", "logo_content_type", "logo_path"):
            if name in columns:
                op.drop_column("companies", name)
