"""Additive schema compatibility for pre-existing local databases.

Alembic (via ``python -m app.migrate``, which backs up first) is the
canonical upgrade path. This shim only adds nullable/defaulted columns
introduced after a database or backup was created, so restoring an
older backup, or starting against an older database, does not crash
the app. It never drops or rewrites existing data.

``CURRENT_SCHEMA_VERSION`` is stamped into SQLite ``PRAGMA
user_version`` and recorded in backup manifests. A backup whose schema
version is newer than this build understands is refused on restore
instead of being silently misread; older (including unstamped, 0)
backups are accepted and brought forward additively.
"""

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

CURRENT_SCHEMA_VERSION = 6

# table -> {column: DDL} additive columns.
_ADDITIVE_COLUMNS: dict[str, dict[str, str]] = {
    "companies": {
        "logo_path": "VARCHAR(500)",
        "logo_content_type": "VARCHAR(100)",
        "payroll_period": "VARCHAR(20) NOT NULL DEFAULT 'monthly'",
        "unpaid_leave_day_count": "VARCHAR(20) NOT NULL DEFAULT 'working'",
    },
    "payroll_runs": {
        "version": "INTEGER NOT NULL DEFAULT 0",
        "currency": "VARCHAR(10) NOT NULL DEFAULT 'PKR'",
        "unpaid_leave_day_count": "VARCHAR(20) NOT NULL DEFAULT 'working'",
        "company_name_snapshot": "VARCHAR(200)",
        "company_contact_snapshot": "VARCHAR(1000)",
        "company_logo_snapshot_path": "VARCHAR(500)",
    },
    "employees": {
        "archived_date": "DATE",
    },
    "payroll_lines": {
        "department_snapshot": "VARCHAR(200)",
        "designation_snapshot": "VARCHAR(200)",
        "bank_details_snapshot": "VARCHAR(500)",
        "joining_date_snapshot": "DATE",
    },
    "session_tokens": {
        "last_seen_at": "DATETIME",
    },
}

# Tables that must exist for the app to be usable. Newer optional
# tables (notifications, audit_log, role_permissions, app_meta,
# idempotency_keys) are recreated by create_all on restore/startup;
# the tables below hold irreplaceable records (a backup without
# ``users`` would lock the owner out permanently).
REQUIRED_TABLES = frozenset(
    {
        "companies",
        "users",
        "employees",
        "salary_structures",
        "salary_components",
        "attendance",
        "holidays",
        "leave_categories",
        "leave_requests",
        "payroll_runs",
        "payroll_lines",
        "payroll_line_components",
        "payroll_adjustments",
    }
)

# Minimum columns per required table; a table present but missing
# these is not a usable backup of this application.
REQUIRED_COLUMNS: dict[str, frozenset[str]] = {
    "companies": frozenset({"id", "name"}),
    "users": frozenset({"id", "username", "password_hash", "role"}),
    "employees": frozenset({"id", "code", "name", "status"}),
    "salary_structures": frozenset({"id", "employee_id", "basic_minor"}),
    "salary_components": frozenset({"id", "structure_id", "name", "kind"}),
    "attendance": frozenset({"id", "employee_id", "date", "status"}),
    "holidays": frozenset({"id", "date", "name"}),
    "leave_categories": frozenset({"id", "name", "is_paid"}),
    "leave_requests": frozenset(
        {"id", "employee_id", "category_id", "start_date", "end_date", "days"}
    ),
    "payroll_runs": frozenset({"id", "month", "status"}),
    "payroll_lines": frozenset({"id", "run_id", "employee_id", "net_minor"}),
    "payroll_line_components": frozenset({"id", "line_id", "name", "kind"}),
    "payroll_adjustments": frozenset({"id", "run_id", "line_id", "amount_minor"}),
}


def schema_version(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text("PRAGMA user_version")).scalar() or 0)


def stamp_schema_version(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(text(f"PRAGMA user_version = {CURRENT_SCHEMA_VERSION}"))


def missing_schema_pieces(engine: Engine) -> list[str]:
    """Schema pieces this build would add to an existing database."""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    missing: list[str] = []
    for table, columns in _ADDITIVE_COLUMNS.items():
        if table not in tables:
            continue
        existing = {column["name"] for column in inspector.get_columns(table)}
        missing.extend(f"{table}.{name}" for name in columns if name not in existing)
    return missing


def ensure_schema_columns(engine: Engine) -> list[str]:
    """Add missing additive columns + the company singleton index.

    Returns the column names added. The unique index on a constant
    expression enforces the one-company-per-installation rule in the
    database itself, so concurrent setup requests cannot both insert
    a company. If duplicate companies already exist the index cannot
    be created; that pre-existing state is left alone (setup is
    already complete and refuses) rather than bricking startup.
    """
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    added: list[str] = []
    with engine.begin() as conn:
        for table, columns in _ADDITIVE_COLUMNS.items():
            if table not in tables:
                continue
            existing = {column["name"] for column in inspector.get_columns(table)}
            for name, ddl in columns.items():
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
                    added.append(name)
        if "companies" in tables:
            # Savepoint: a duplicate-company database must not roll
            # back the column additions above.
            try:
                with conn.begin_nested():
                    conn.execute(
                        text(
                            "CREATE UNIQUE INDEX IF NOT EXISTS "
                            "uq_companies_singleton ON companies ((1))"
                        )
                    )
            except Exception:  # noqa: BLE001 - duplicates pre-exist
                pass
    return added


def ensure_company_columns(engine: Engine) -> list[str]:
    """Backwards-compatible alias (older callers/tests)."""
    return ensure_schema_columns(engine)
