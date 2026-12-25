"""Review-fix schema (schema version 5)

Revision ID: e5f60a1b2c34
Revises: d8e52a1c9f04
Create Date: 2026-12-24

Additive only: unpaid-leave day-count setting + run snapshot,
employee archived_date, payslip snapshots, session last_seen_at,
idempotency_keys table, company singleton unique index. Idempotent:
columns/tables may already exist via create_all + the compat shim on
a local run against an older database. Run through
`python -m app.migrate` so a verified backup is taken first.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e5f60a1b2c34"
down_revision: str | None = "d8e52a1c9f04"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS: dict[str, list[sa.Column]] = {
    "companies": [
        sa.Column(
            "unpaid_leave_day_count",
            sa.String(20),
            nullable=False,
            server_default="working",
        ),
    ],
    "payroll_runs": [
        sa.Column(
            "unpaid_leave_day_count",
            sa.String(20),
            nullable=False,
            server_default="working",
        ),
        sa.Column("company_name_snapshot", sa.String(200), nullable=True),
        sa.Column("company_contact_snapshot", sa.String(1000), nullable=True),
        sa.Column("company_logo_snapshot_path", sa.String(500), nullable=True),
    ],
    "employees": [
        sa.Column("archived_date", sa.Date(), nullable=True),
    ],
    "payroll_lines": [
        sa.Column("department_snapshot", sa.String(200), nullable=True),
        sa.Column("designation_snapshot", sa.String(200), nullable=True),
        sa.Column("bank_details_snapshot", sa.String(500), nullable=True),
        sa.Column("joining_date_snapshot", sa.Date(), nullable=True),
    ],
    "session_tokens": [
        sa.Column("last_seen_at", sa.DateTime(), nullable=True),
    ],
}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    for table, columns in _COLUMNS.items():
        if table not in tables:
            continue
        existing = {column["name"] for column in inspector.get_columns(table)}
        for column in columns:
            if column.name not in existing:
                op.add_column(table, column)
    if "idempotency_keys" not in tables:
        op.create_table(
            "idempotency_keys",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("scope", sa.String(200), nullable=False),
            sa.Column("key", sa.String(200), nullable=False),
            sa.Column("request_hash", sa.String(64), nullable=False),
            sa.Column("response_json", sa.Text(), nullable=False),
            sa.Column(
                "status_code", sa.Integer(), nullable=False, server_default="200"
            ),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "user_id", "scope", "key", name="uq_idempotency_user_scope_key"
            ),
        )
        op.create_index("ix_idempotency_keys_user_id", "idempotency_keys", ["user_id"])
        op.create_index("ix_idempotency_keys_scope", "idempotency_keys", ["scope"])
    if "companies" in tables:
        # One company per installation, enforced in the database so
        # concurrent setup cannot insert two. Skipped (not failed)
        # if duplicate companies somehow already exist.
        try:
            with bind.begin_nested():
                op.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS "
                    "uq_companies_singleton ON companies ((1))"
                )
        except Exception:  # noqa: BLE001 - duplicates pre-exist
            pass
    op.execute("PRAGMA user_version = 5")


def downgrade() -> None:
    # Additive columns are left in place (dropping them would lose
    # settings/snapshots); only the new table/index are removed.
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "idempotency_keys" in inspector.get_table_names():
        op.drop_table("idempotency_keys")
    op.execute("DROP INDEX IF EXISTS uq_companies_singleton")
    op.execute("PRAGMA user_version = 0")
