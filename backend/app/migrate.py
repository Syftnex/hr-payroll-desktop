"""Database migration entrypoint with verified pre-migration backup.

FR-UPD-002/003: before any schema migration, create a full backup
(database + data/files) under ``data/backups/`` and verify it
(manifest SHA-256 + SQLite integrity check). If the backup cannot be
created or verified, abort without running the migration. If the
migration itself fails, report a recoverable error, keep the
pre-migration backup, and never delete or reset customer data.

Usage (from backend/):
    .venv/bin/python -m app.migrate [--revision head]

A fresh install (no database file yet) skips the backup step.
Signed update packages are verified in app.services.update /
POST /api/update/apply (FR-UPD-001), which reuses this backup +
migration flow.
"""

import argparse
import sys
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote

from alembic.config import Config

from app.core.config import get_settings
from app.core.paths import backups_dir, ensure_data_dirs
from app.db.models import utcnow
from app.services.backup import BackupError, db_path, write_verified_backup


def run_alembic_upgrade(revision: str = "head") -> None:
    from alembic import command

    backend_dir = Path(__file__).resolve().parents[1]
    config = Config(str(backend_dir / "alembic.ini"))
    config.set_main_option("script_location", str(backend_dir / "alembic"))
    config.set_main_option("sqlalchemy.url", get_settings().database_url)
    _stamp_unstamped_existing_schema(config)
    command.upgrade(config, revision)
    # Additive shim + schema-version stamp for databases whose
    # alembic history predates the newest columns.
    from sqlalchemy import create_engine

    from app.db.compat import ensure_schema_columns, stamp_schema_version

    engine = create_engine(get_settings().database_url)
    try:
        ensure_schema_columns(engine)
        # Encrypt legacy plaintext sensitive columns (the verified
        # backup above precedes this; idempotent + transactional).
        from app.db.encrypted_types import encrypt_plaintext_columns
        from app.db.session import restrict_database_files

        encrypt_plaintext_columns(engine)
        stamp_schema_version(engine)
        restrict_database_files(get_settings().database_url)
    finally:
        engine.dispose()


def _stamp_unstamped_existing_schema(config: Config) -> None:
    """Databases created by create_all have no alembic_version row.

    Their schema is brought to head additively (create_all for new
    tables + company column shim), then stamped head so the upgrade
    is a no-op instead of failing on existing tables. Fresh/empty
    databases are left for the real migrations.
    """
    import sqlite3

    from alembic import command

    try:
        path = db_path()
    except BackupError:
        return
    if not path.exists() or path.stat().st_size == 0:
        return
    conn = sqlite3.connect(f"file:{quote(str(path))}?mode=ro", uri=True)
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        stamped = False
        if "alembic_version" in tables:
            stamped = (
                conn.execute("SELECT COUNT(*) FROM alembic_version").fetchone()[0] > 0
            )
    finally:
        conn.close()
    if "companies" not in tables or stamped:
        return
    from sqlalchemy import create_engine

    from app.db import models  # noqa: F401  (register tables)
    from app.db.compat import ensure_schema_columns
    from app.db.session import Base

    engine = create_engine(get_settings().database_url)
    try:
        Base.metadata.create_all(engine)
        ensure_schema_columns(engine)
    finally:
        engine.dispose()
    command.stamp(config, "head")


def run_migration(
    revision: str = "head",
    *,
    backup_fn: Callable[[Path], Path] | None = None,
    upgrade_fn: Callable[[str], None] | None = None,
    database_file: Path | None = None,
    backup_destination: Path | None = None,
) -> Path | None:
    """Back up (verified) then migrate. Returns the backup path or None.

    Raises BackupError before migrating if the backup fails; re-raises
    migration errors after preserving the backup.
    """
    ensure_data_dirs()
    database_file = database_file if database_file is not None else db_path()
    backup_path: Path | None = None
    if database_file.exists() and database_file.stat().st_size > 0:
        stamp = utcnow().strftime("%Y%m%d-%H%M%S")
        backup_path = backup_destination or (
            backups_dir() / f"pre-migration-backup-{stamp}.zip.enc"
        )
        # Verified backup first; any failure aborts before migration.
        backup_path = (backup_fn or write_verified_backup)(backup_path)
    (upgrade_fn or run_alembic_upgrade)(revision)
    return backup_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="head")
    args = parser.parse_args(argv)
    try:
        backup_path = run_migration(args.revision)
    except BackupError as exc:
        print(
            f"Migration aborted: verified pre-migration backup failed ({exc}). "
            "No migration was run and your data was not changed.",
            file=sys.stderr,
        )
        return 2
    except Exception as exc:  # migration failure: keep data + backup
        print(
            f"Migration failed ({exc}). Your data has not been deleted or "
            "reset. The verified pre-migration backup is in "
            f"{backups_dir()} — restore it from Settings > Backup if needed, "
            "then retry the update.",
            file=sys.stderr,
        )
        return 1
    if backup_path is not None:
        print(f"Verified pre-migration backup: {backup_path}")
    else:
        print("Fresh install: no existing database, backup step skipped.")
    print(f"Database migrated to revision: {args.revision}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
