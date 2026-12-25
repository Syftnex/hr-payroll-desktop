"""Security schema v6: persistent login throttling + payroll version.

Adds ``login_attempts`` (persistent login throttling) and
``payroll_runs.version`` (optimistic locking for the atomic finalize
claim). Sensitive-column encryption needs no DDL: ciphertext is TEXT
and SQLite affinity stores it losslessly in the existing
VARCHAR/INTEGER columns; plaintext values are encrypted in place at
startup (``app.db.encrypted_types.encrypt_plaintext_columns``) after
a verified automatic backup.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f2a8c61d9b47"
down_revision: str | None = "e5f60a1b2c34"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = inspector.get_table_names()
    if "login_attempts" not in tables:
        op.create_table(
            "login_attempts",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("username_key", sa.String(100), nullable=False),
            sa.Column("attempted_at", sa.DateTime(), nullable=False),
        )
        op.create_index(
            "ix_login_attempts_username_key", "login_attempts", ["username_key"]
        )
        op.create_index(
            "ix_login_attempts_attempted_at", "login_attempts", ["attempted_at"]
        )
    if "payroll_runs" in tables:
        columns = {c["name"] for c in inspector.get_columns("payroll_runs")}
        if "version" not in columns:
            op.add_column(
                "payroll_runs",
                sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
            )
    op.execute("PRAGMA user_version = 6")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "login_attempts" in inspector.get_table_names():
        op.drop_table("login_attempts")
    # payroll_runs.version is left in place (additive, harmless);
    # encrypted column values are NOT decrypted by a downgrade —
    # restore a passphrase backup to return to a pre-encryption build.
    op.execute("PRAGMA user_version = 5")
