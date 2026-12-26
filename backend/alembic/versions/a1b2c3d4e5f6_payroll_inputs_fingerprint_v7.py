"""Payroll draft inputs fingerprint (schema v7).

Adds ``payroll_runs.inputs_fingerprint`` so finalize can refuse a
draft whose attendance, leave or salary inputs changed after it was
generated. Existing drafts keep NULL and must be recomputed once.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a1b2c3d4e5f6"
down_revision: str | None = "f2a8c61d9b47"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if "payroll_runs" in sa.inspect(bind).get_table_names():
        columns = {c["name"] for c in sa.inspect(bind).get_columns("payroll_runs")}
        if "inputs_fingerprint" not in columns:
            op.add_column(
                "payroll_runs",
                sa.Column("inputs_fingerprint", sa.String(64), nullable=True),
            )
    op.execute("PRAGMA user_version = 7")


def downgrade() -> None:
    # Additive column is left in place; older builds ignore it.
    op.execute("PRAGMA user_version = 6")
