"""Transparent AES-256-GCM column encryption (item 1).

``EncryptedText``/``EncryptedInt`` are SQLAlchemy ``TypeDecorator``s:
application code reads/writes plain ``str``/``int``; the database
stores ``enc:v1:<base64url(nonce||ciphertext)>`` with
``table.column`` as additional authenticated data.

Legacy plaintext tolerance: values without the ``enc:v1:`` prefix
(pre-encryption databases, databases inside passphrase backups) are
returned as-is on read, so ``encrypt_plaintext_columns`` can migrate
them in place and a restored backup can be re-encrypted under the
local key. Writes always encrypt.

Storage type is TEXT. Existing databases keep their declared column
types (VARCHAR(n)/INTEGER): SQLite type affinity stores the
ciphertext text losslessly in both, and the ``>= 0`` check
constraints on salary amounts still hold because TEXT sorts above
INTEGER in SQLite comparisons. No table-rebuild migration is needed;
fresh databases get TEXT columns from the models.
"""

from typing import Any

from sqlalchemy import Text, text
from sqlalchemy.engine import Engine
from sqlalchemy.types import TypeDecorator

from app.core.encryption import decrypt_text, encrypt_text, is_encrypted

# table -> {column: "text"|"int"} — every column stored encrypted.
# Salary/payroll amounts, CNIC, bank details and contact details.
# Names, codes, departments, dates and statuses stay plaintext so
# search/sorting/reporting keep working (see docs/SECURITY.md).
SENSITIVE_COLUMNS: dict[str, dict[str, str]] = {
    "companies": {"address": "text", "phone": "text", "email": "text"},
    "employees": {
        "phone": "text",
        "email": "text",
        "cnic": "text",
        "address": "text",
        "bank_details": "text",
        "emergency_contact": "text",
    },
    "salary_structures": {"basic_minor": "int"},
    "salary_components": {"amount_minor": "int"},
    "attendance": {"note": "text"},
    "attendance_audit": {"reason": "text"},
    "leave_requests": {"notes": "text"},
    "payroll_runs": {"company_contact_snapshot": "text"},
    "payroll_lines": {
        "bank_details_snapshot": "text",
        "basic_minor": "int",
        "gross_minor": "int",
        "deductions_minor": "int",
        "net_minor": "int",
        "payment_reference": "text",
    },
    "payroll_line_components": {"amount_minor": "int"},
    "payroll_adjustments": {"description": "text", "amount_minor": "int"},
}


class EncryptedText(TypeDecorator[str]):
    """str in Python, enc:v1 ciphertext TEXT in the database."""

    impl = Text
    cache_ok = True

    def __init__(self, context: str) -> None:
        super().__init__()
        self.context = context

    def process_bind_param(self, value: str | None, dialect: Any) -> str | None:
        if value is None:
            return None
        return encrypt_text(value, self.context)

    def process_result_value(self, value: Any, dialect: Any) -> str | None:
        if value is None:
            return None
        if is_encrypted(value):
            return decrypt_text(str(value), self.context)
        return str(value)  # legacy plaintext, migrated at startup


class EncryptedInt(TypeDecorator[int]):
    """int in Python (minor units), enc:v1 ciphertext TEXT in the DB."""

    impl = Text
    cache_ok = True

    def __init__(self, context: str) -> None:
        super().__init__()
        self.context = context

    def process_bind_param(self, value: int | None, dialect: Any) -> str | None:
        if value is None:
            return None
        return encrypt_text(str(int(value)), self.context)

    def process_result_value(self, value: Any, dialect: Any) -> int | None:
        if value is None:
            return None
        if isinstance(value, int):
            return value  # legacy plaintext integer
        if is_encrypted(value):
            return int(decrypt_text(str(value), self.context))
        return int(value)  # legacy numeric text


def plaintext_sensitive_count(engine: Engine) -> int:
    """How many sensitive values are still stored as plaintext."""
    total = 0
    with engine.connect() as conn:
        tables = {
            str(row[0])
            for row in conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table'")
            )
        }
        for table, columns in SENSITIVE_COLUMNS.items():
            if table not in tables:
                continue
            existing = {
                str(row[1]) for row in conn.execute(text(f"PRAGMA table_info({table})"))
            }
            for column in columns:
                if column not in existing:
                    continue
                total += int(
                    conn.execute(
                        text(
                            f"SELECT COUNT(*) FROM {table} "
                            f"WHERE {column} IS NOT NULL "
                            f"AND CAST({column} AS TEXT) NOT LIKE 'enc:v1:%'"
                        )
                    ).scalar()
                    or 0
                )
    return total


def encrypt_plaintext_columns(engine: Engine) -> int:
    """Encrypt every plaintext sensitive value in place; return count.

    Idempotent (already-encrypted values are skipped) and atomic:
    all updates run in one transaction, so a failure (e.g. key
    unavailable) leaves the database untouched.
    """
    updated = 0
    with engine.begin() as conn:
        tables = {
            str(row[0])
            for row in conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table'")
            )
        }
        for table, columns in SENSITIVE_COLUMNS.items():
            if table not in tables:
                continue
            existing = {
                str(row[1]) for row in conn.execute(text(f"PRAGMA table_info({table})"))
            }
            for column in columns:
                if column not in existing:
                    continue
                rows = conn.execute(
                    text(
                        f"SELECT rowid, {column} FROM {table} "
                        f"WHERE {column} IS NOT NULL "
                        f"AND CAST({column} AS TEXT) NOT LIKE 'enc:v1:%'"
                    )
                ).fetchall()
                for rowid, value in rows:
                    conn.execute(
                        text(f"UPDATE {table} SET {column} = :value WHERE rowid = :id"),
                        {
                            "value": encrypt_text(str(value), f"{table}.{column}"),
                            "id": rowid,
                        },
                    )
                    updated += 1
    return updated


def decrypt_columns_in_sqlite_file(db_path: str) -> int:
    """Decrypt sensitive columns inside a standalone SQLite file.

    Used on the database copy placed inside a backup, so the backup
    is portable: passphrase backups can be restored on another
    installation (columns are re-encrypted under that installation's
    key on restore), and automatic backups rely on their whole-file
    encryption instead of the column key. Plaintext values (legacy)
    are left as they are. Raises DecryptionError if a value cannot
    be decrypted with the local key (wrong-key database).
    """
    import sqlite3

    updated = 0
    conn = sqlite3.connect(db_path)
    try:
        tables = {
            str(row[0])
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        for table, columns in SENSITIVE_COLUMNS.items():
            if table not in tables:
                continue
            existing = {
                str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})")
            }
            for column, kind in columns.items():
                if column not in existing:
                    continue
                rows = conn.execute(
                    f"SELECT rowid, {column} FROM {table} "
                    f"WHERE {column} IS NOT NULL "
                    f"AND CAST({column} AS TEXT) LIKE 'enc:v1:%'"
                ).fetchall()
                for rowid, value in rows:
                    plain = decrypt_text(str(value), f"{table}.{column}")
                    conn.execute(
                        f"UPDATE {table} SET {column} = ? WHERE rowid = ?",
                        (int(plain) if kind == "int" else plain, rowid),
                    )
                    updated += 1
        conn.commit()
        # Purge freed pages that still hold ciphertext/plaintext
        # remnants, and fold the WAL back into the main file.
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("VACUUM")
        conn.commit()
    finally:
        conn.close()
    return updated
