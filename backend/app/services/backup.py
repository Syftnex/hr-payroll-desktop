"""Full backup / verified restore helpers (FR-DATA-002/003/005/007, FR-UPD-002).

A backup zip contains:
  database.db      SQLite database snapshot
  files/<...>      every uploaded file/document under data/files
  manifest.json    {app, format_version, created_at, files: {name: sha256}}

Restore validation is strict and happens before current data is touched:
archive member names must be exactly database.db, manifest.json or
files/<relative path> (no absolute paths, ``..``, backslashes, duplicates
or symlinks), every member must be listed in the manifest with a matching
SHA-256, and the database must pass SQLite integrity_check +
foreign_key_check, contain every required table/column (including
``users`` and ``companies``, each with at least one row, so a restore
can never lock the owner out), and carry a schema version this build
understands. Members are decompressed by streaming with hard caps on
declared and actual sizes, so a crafted zip cannot expand unbounded
in memory before limits apply. Backups made before files were
included (database + manifest only) still restore.
"""

import base64
import hashlib
import io
import json
import os
import shutil
import sqlite3
import uuid
import zipfile
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import TypedDict
from urllib.parse import quote

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.encryption import (
    DecryptionError,
    EncryptionKeyError,
    decrypt_bytes,
    encrypt_bytes,
)
from app.core.fsperms import (
    ensure_private_dir,
    restrict_file,
    write_private_bytes,
)
from app.core.paths import backups_dir, data_dir, ensure_data_dirs, files_dir
from app.db.compat import (
    CURRENT_SCHEMA_VERSION,
    REQUIRED_COLUMNS,
    REQUIRED_TABLES,
)
from app.db.models import AppMeta, utcnow

BACKUP_DUE_AFTER_DAYS = 7
MAX_BACKUP_BYTES = 200_000_000
MAX_UNCOMPRESSED_BYTES = 500_000_000
MAX_MANIFEST_BYTES = 1_000_000
MAX_BACKUP_MEMBERS = 10_000
_CHUNK = 1024 * 1024


def read_zip_member_capped(
    archive: zipfile.ZipFile, info: zipfile.ZipInfo, cap: int
) -> bytes:
    """Stream-decompress one member, aborting past ``cap`` bytes.

    The declared size is checked first, but the cap is enforced on
    the bytes actually produced, so a lying header cannot expand
    memory before the limit applies.
    """
    if info.file_size > cap:
        raise BackupError("Backup contents are too large")
    chunks: list[bytes] = []
    total = 0
    with archive.open(info) as stream:
        while True:
            chunk = stream.read(_CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > cap:
                raise BackupError("Backup contents are too large")
            chunks.append(chunk)
    return b"".join(chunks)


LAST_BACKUP_KEY = "last_backup_at"


class BackupError(ValueError):
    """Backup is corrupt/incompatible or could not be created."""


def db_path(settings: Settings | None = None) -> Path:
    url = (settings or get_settings()).database_url
    if not url.startswith("sqlite:///"):
        raise BackupError("Backup requires the local SQLite database")
    return Path(url.removeprefix("sqlite:///"))


def _collect_files(settings: Settings) -> dict[str, bytes]:
    """All regular files under data/files, keyed by archive name.

    Symlinks are skipped so a backup can never pull in files from
    outside the data directory.
    """
    root = files_dir(settings)
    collected: dict[str, bytes] = {}
    if not root.is_dir():
        return collected
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        collected[f"files/{rel}"] = path.read_bytes()
    return collected


def make_backup_bytes(
    session: Session | None = None, settings: Settings | None = None
) -> bytes:
    """Build a full backup zip (database + data/files + manifest)."""
    settings = settings or get_settings()
    ensure_data_dirs(settings)
    if session is not None:
        from sqlalchemy import text

        session.execute(text("PRAGMA wal_checkpoint(TRUNCATE)"))
        session.commit()
    path = db_path(settings)
    if not path.exists():
        raise BackupError("Database file not found")
    members: dict[str, bytes] = {"database.db": _portable_db_bytes(path, settings)}
    members.update(_collect_files(settings))
    manifest = {
        "app": "syftnex-hr-payroll-desktop",
        "format_version": 2,
        "schema_version": _db_schema_version(members["database.db"]),
        # Sensitive columns are decrypted in the backup copy so the
        # backup is portable; confidentiality comes from encrypting
        # the whole backup (passphrase or data key). A plain .zip
        # backup therefore contains readable sensitive data.
        "sensitive_columns": "plaintext-in-backup",
        "created_at": utcnow().isoformat() + "Z",
        "files": {
            name: hashlib.sha256(data).hexdigest()
            for name, data in sorted(members.items())
        },
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(members.items()):
            archive.writestr(name, data)
        archive.writestr("manifest.json", json.dumps(manifest, indent=2))
    return buffer.getvalue()


def _portable_db_bytes(path: Path, settings: Settings) -> bytes:
    """Database copy with sensitive columns decrypted (see manifest).

    Without this, a backup could only be restored on the installation
    whose data key encrypted the columns. On restore the columns are
    re-encrypted under the restoring installation's key.
    """
    from app.db.encrypted_types import decrypt_columns_in_sqlite_file

    temp_path = data_dir(settings) / f".backup-db-{uuid.uuid4().hex}.db"
    try:
        write_private_bytes(temp_path, path.read_bytes())
        try:
            decrypt_columns_in_sqlite_file(str(temp_path))
        except (DecryptionError, EncryptionKeyError) as exc:
            raise BackupError(
                "Backup failed: sensitive data could not be decrypted "
                f"with this installation's data key ({exc})"
            ) from exc
        return temp_path.read_bytes()
    finally:
        for suffix in ("", "-wal", "-shm"):
            Path(str(temp_path) + suffix).unlink(missing_ok=True)


def _db_schema_version(db_bytes: bytes) -> int:
    """PRAGMA user_version of a database image (0 when unstamped)."""
    ensure_data_dirs()
    temp_path = data_dir() / f".schema-check-{uuid.uuid4().hex}.db"
    try:
        write_private_bytes(temp_path, db_bytes)
        conn = sqlite3.connect(f"file:{quote(str(temp_path))}?mode=ro", uri=True)
        try:
            return int(conn.execute("PRAGMA user_version").fetchone()[0] or 0)
        finally:
            conn.close()
    except sqlite3.Error:
        return 0
    finally:
        temp_path.unlink(missing_ok=True)


def _check_member_name(name: str) -> None:
    if name in ("database.db", "manifest.json"):
        return
    pure = PurePosixPath(name)
    if (
        not name.startswith("files/")
        or name.endswith("/")
        or "\\" in name
        or pure.is_absolute()
        or any(part in ("", ".", "..") for part in pure.parts)
    ):
        raise BackupError(f"Unsafe or unexpected backup member: {name!r}")


def verify_backup_bytes(
    raw: bytes,
) -> tuple[dict[str, object], bytes, dict[str, bytes]]:
    """Validate a backup fully; return (manifest, db_bytes, files).

    ``files`` maps paths relative to data/files to their bytes.
    Raises BackupError without touching current data on any problem.
    """
    if len(raw) > MAX_BACKUP_BYTES:
        raise BackupError("Backup file is too large")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_BACKUP_MEMBERS:
                raise BackupError("Backup contains too many files")
            names = [info.filename for info in infos]
            if len(names) != len(set(names)):
                raise BackupError("Backup contains duplicate members")
            for info in infos:
                _check_member_name(info.filename)
                # Reject symlinks (unix file type 0o120000 in external attrs).
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise BackupError("Backup contains a symlink member")
            if sum(info.file_size for info in infos) > MAX_UNCOMPRESSED_BYTES:
                raise BackupError("Backup contents are too large")
            if "database.db" not in names or "manifest.json" not in names:
                raise BackupError("Backup is missing database.db or manifest.json")
            by_name = {info.filename: info for info in infos}
            manifest = json.loads(
                read_zip_member_capped(
                    archive, by_name["manifest.json"], MAX_MANIFEST_BYTES
                )
            )
            members = {}
            remaining = MAX_UNCOMPRESSED_BYTES
            for name in names:
                if name == "manifest.json":
                    continue
                data = read_zip_member_capped(archive, by_name[name], remaining)
                remaining -= len(data)
                members[name] = data
    except BackupError:
        raise
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError, RuntimeError) as exc:
        raise BackupError("Backup file is corrupt or incompatible") from exc
    if not isinstance(manifest, dict):
        raise BackupError("Backup manifest is invalid")
    # Pre-files backups have no app/format_version; when present they
    # must identify this application and a supported format.
    if manifest.get("app", "syftnex-hr-payroll-desktop") != (
        "syftnex-hr-payroll-desktop"
    ) or manifest.get("format_version", 2) not in (1, 2):
        raise BackupError("Backup manifest is for a different application or format")
    manifest_schema = manifest.get("schema_version", 0)
    if not isinstance(manifest_schema, int) or manifest_schema < 0:
        raise BackupError("Backup manifest schema version is invalid")
    if manifest_schema > CURRENT_SCHEMA_VERSION:
        raise BackupError(
            "Backup was created by a newer version of HR Payroll "
            f"(schema {manifest_schema}); update the app before restoring it"
        )
    checksums = manifest.get("files")
    if (
        not isinstance(checksums, dict)
        or set(checksums) != set(members)
        or not all(isinstance(value, str) for value in checksums.values())
    ):
        raise BackupError("Backup manifest does not match archive contents")
    for name, data in members.items():
        if checksums.get(name) != hashlib.sha256(data).hexdigest():
            raise BackupError("Backup integrity check failed (checksum)")
    db_bytes = members.pop("database.db")
    _check_database(db_bytes)
    files = {name.removeprefix("files/"): data for name, data in members.items()}
    return manifest, db_bytes, files


def _check_database(db_bytes: bytes) -> None:
    """Full restore validation of the database image, via a temp file.

    Integrity + foreign keys, every required table/column, at least
    one company and one user (a restore must never lock the owner
    out), and a schema version this build understands.
    """
    ensure_data_dirs()
    temp_path = data_dir() / f".restore-check-{uuid.uuid4().hex}.db"
    try:
        write_private_bytes(temp_path, db_bytes)
        conn = sqlite3.connect(f"file:{quote(str(temp_path))}?mode=ro", uri=True)
        try:
            result = conn.execute("PRAGMA integrity_check").fetchone()
            fk_violations = conn.execute("PRAGMA foreign_key_check").fetchall()
            version = int(conn.execute("PRAGMA user_version").fetchone()[0] or 0)
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            columns = {
                table: {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
                for table in tables & REQUIRED_TABLES
            }
            counts = {}
            for table in ("companies", "users"):
                if table in tables:
                    counts[table] = conn.execute(
                        f"SELECT COUNT(*) FROM {table}"
                    ).fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error as exc:
        raise BackupError("Backup database failed integrity check") from exc
    finally:
        temp_path.unlink(missing_ok=True)
    if not result or result[0] != "ok":
        raise BackupError("Backup database failed integrity check")
    if version > CURRENT_SCHEMA_VERSION:
        raise BackupError(
            "Backup was created by a newer version of HR Payroll "
            f"(schema {version}); update the app before restoring it"
        )
    missing_tables = sorted(REQUIRED_TABLES - tables)
    if missing_tables:
        raise BackupError(
            "Backup database is missing required table(s): " + ", ".join(missing_tables)
        )
    for table, required in REQUIRED_COLUMNS.items():
        missing = sorted(required - columns.get(table, set()))
        if missing:
            raise BackupError(
                f"Backup database table {table} is missing column(s): "
                + ", ".join(missing)
            )
    if not counts.get("companies") or not counts.get("users"):
        raise BackupError(
            "Backup contains no company or no user account; restoring "
            "it would lock you out, so it was refused"
        )
    if fk_violations:
        raise BackupError("Backup database failed integrity check")


def write_verified_backup(
    destination: Path,
    session: Session | None = None,
    settings: Settings | None = None,
) -> Path:
    """Create an automatic backup and verify it by re-reading it.

    Automatic backups (safety, pre-migration, pre-update) are always
    encrypted with the installation data key — there is no user
    passphrase to ask for — and get a ``.enc`` suffix; the actual
    path written is returned. Raises BackupError (and removes the
    partial file) on any failure, so callers such as the migration
    entrypoint can abort safely.
    """
    payload = make_backup_bytes(session=session, settings=settings)
    verify_backup_bytes(payload)
    try:
        payload = encrypt_backup_with_data_key(payload)
    except (DecryptionError, EncryptionKeyError) as exc:
        raise BackupError(f"Automatic backup encryption failed: {exc}") from exc
    if not destination.name.endswith(".enc"):
        destination = destination.with_name(destination.name + ".enc")
    ensure_private_dir(destination.parent)
    staging = destination.with_suffix(destination.suffix + ".tmp")
    try:
        write_private_bytes(staging, payload)
        verify_backup_bytes(decrypt_backup(staging.read_bytes(), None))
        staging.replace(destination)
        restrict_file(destination)
    except (OSError, BackupError):
        # Remove only our staging file; a pre-existing destination
        # backup must survive a failed overwrite.
        staging.unlink(missing_ok=True)
        raise
    return destination


def safety_backup_path(settings: Settings | None = None) -> Path:
    stamp = utcnow().strftime("%Y%m%d-%H%M%S")
    return backups_dir(settings) / f"safety-backup-{stamp}.zip.enc"


def stage_files_dir(files: dict[str, bytes], settings: Settings | None = None) -> Path:
    """Write restored files into a staging directory (no swap yet).

    Restore uses this so the database and files swaps can be rolled
    back together if anything after the swap fails.
    """
    settings = settings or get_settings()
    parent = data_dir(settings)
    ensure_private_dir(parent)
    staging = parent / f".files-restore-{uuid.uuid4().hex}"
    ensure_private_dir(staging)
    try:
        for rel, data in files.items():
            target = (staging / rel).resolve()
            if not target.is_relative_to(staging.resolve()):
                raise BackupError(f"Unsafe file path in backup: {rel!r}")
            ensure_private_dir(target.parent)
            write_private_bytes(target, data)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return staging


def replace_files_dir(
    files: dict[str, bytes], settings: Settings | None = None
) -> None:
    """Replace data/files contents with restored files, traversal-safe.

    Files are staged in a sibling temp directory and swapped in, so a
    failure mid-write leaves the previous files directory in place.
    """
    settings = settings or get_settings()
    root = files_dir(settings)
    parent = data_dir(settings)
    ensure_private_dir(parent)
    staging = parent / f".files-restore-{uuid.uuid4().hex}"
    ensure_private_dir(staging)
    try:
        for rel, data in files.items():
            target = (staging / rel).resolve()
            if not target.is_relative_to(staging.resolve()):
                raise BackupError(f"Unsafe file path in backup: {rel!r}")
            ensure_private_dir(target.parent)
            write_private_bytes(target, data)
        old = parent / f".files-old-{uuid.uuid4().hex}"
        if root.exists():
            root.replace(old)
        try:
            staging.replace(root)
        except OSError:
            if old.exists() and not root.exists():
                old.replace(root)
            raise
        shutil.rmtree(old, ignore_errors=True)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


# ------------------------------------------------------- prompted backups


def record_backup(session: Session, when: datetime | None = None) -> datetime:
    """Remember a successful user backup (FR-DATA-003)."""
    when = when or utcnow()
    row = session.get(AppMeta, LAST_BACKUP_KEY)
    if row is None:
        session.add(AppMeta(key=LAST_BACKUP_KEY, value=when.isoformat() + "Z"))
    else:
        row.value = when.isoformat() + "Z"
    session.commit()
    return when


def last_backup_at(session: Session) -> datetime | None:
    row = session.get(AppMeta, LAST_BACKUP_KEY)
    if row is None:
        return None
    try:
        return datetime.fromisoformat(row.value.removesuffix("Z"))
    except ValueError:
        return None


class BackupStatus(TypedDict):
    last_backup_at: str | None
    backup_due: bool
    due_after_days: int
    days_since_backup: int | None
    scheduled_enabled: bool
    destination_configured: bool


class BackupConfig(TypedDict):
    interval_days: int
    destination_dir: str | None
    enabled: bool


def backup_status(session: Session, now: datetime | None = None) -> BackupStatus:
    """Prompted/scheduled backup status (FR-DATA-003).

    Due when backups are enabled and either never backed up or the
    configured interval (default 7 days) has elapsed.
    """
    now = now or utcnow()
    config = backup_config(session)
    last = last_backup_at(session)
    days_since = (now - last).days if last is not None else None
    due = config["enabled"] and (
        last is None or now - last >= timedelta(days=config["interval_days"])
    )
    return {
        "last_backup_at": last.isoformat() + "Z" if last else None,
        "backup_due": due,
        "due_after_days": config["interval_days"],
        "days_since_backup": days_since,
        "scheduled_enabled": config["enabled"],
        "destination_configured": bool(config["destination_dir"]),
    }


# ------------------------------------------------- scheduled backup config
# Stored in app_meta. The destination may be an external/removable
# folder; when set, backups are also written there (verified). The
# passphrase is never stored, so scheduled/destination copies are
# encrypted with the installation data key instead (restorable on
# this installation; use a passphrase backup for portability).

CONFIG_INTERVAL_KEY = "backup_interval_days"
CONFIG_DESTINATION_KEY = "backup_destination_dir"
CONFIG_ENABLED_KEY = "backup_scheduled_enabled"


def _meta_get(session: Session, key: str) -> str | None:
    row = session.get(AppMeta, key)
    return row.value if row else None


def _meta_set(session: Session, key: str, value: str) -> None:
    row = session.get(AppMeta, key)
    if row is None:
        session.add(AppMeta(key=key, value=value))
    else:
        row.value = value


def backup_config(session: Session) -> BackupConfig:
    try:
        interval = int(_meta_get(session, CONFIG_INTERVAL_KEY) or BACKUP_DUE_AFTER_DAYS)
    except ValueError:
        interval = BACKUP_DUE_AFTER_DAYS
    return {
        "interval_days": min(max(interval, 1), 365),
        "destination_dir": _meta_get(session, CONFIG_DESTINATION_KEY) or None,
        "enabled": (_meta_get(session, CONFIG_ENABLED_KEY) or "true") == "true",
    }


def set_backup_config(
    session: Session,
    *,
    interval_days: int,
    destination_dir: str | None,
    enabled: bool,
) -> BackupConfig:
    """Validate (create + writable probe) and store backup config."""
    if not 1 <= interval_days <= 365:
        raise BackupError("interval_days must be between 1 and 365")
    destination = (destination_dir or "").strip() or None
    if destination is not None:
        path = Path(destination)
        if not path.is_absolute():
            raise BackupError("Backup destination must be an absolute folder path")
        try:
            path.mkdir(parents=True, exist_ok=True)
            probe = path / ".syftnex-write-test"
            write_private_bytes(probe, b"ok")
            probe.unlink()
        except OSError as exc:
            raise BackupError(
                f"Backup destination is not writable: {destination}"
            ) from exc
    _meta_set(session, CONFIG_INTERVAL_KEY, str(interval_days))
    _meta_set(session, CONFIG_DESTINATION_KEY, destination or "")
    _meta_set(session, CONFIG_ENABLED_KEY, "true" if enabled else "false")
    session.commit()
    return backup_config(session)


def save_backup_to_destination(
    payload: bytes, filename: str, destination_dir: str
) -> Path:
    """Write a backup copy to the configured folder and verify it.

    Plain and data-key-encrypted copies are verified by re-reading;
    a passphrase-encrypted copy cannot be verified here (it was
    verified before encryption). The file is restricted to the
    owner; the user-chosen destination folder itself is not chmodded.
    """
    if not is_encrypted_backup(payload):
        verify_backup_bytes(payload)
    elif backup_encryption_kind(payload) == "data-key":
        verify_backup_bytes(decrypt_backup(payload, None))
    destination = Path(destination_dir)
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / filename
    staging = destination / (filename + ".tmp")
    try:
        write_private_bytes(staging, payload)
        staging.replace(target)
        restrict_file(target)
    except OSError as exc:
        staging.unlink(missing_ok=True)
        raise BackupError(f"Could not save backup to {destination_dir}: {exc}") from exc
    return target


# ------------------------------------------------------- encrypted backup
# FR-DATA-005: AES-256-GCM. Two key sources, same container zip
# (encryption.json header + encrypted.bin ciphertext of the normal
# backup zip):
#   encrypted-backup-1     key from the user passphrase via scrypt;
#                          passphrase never stored, portable.
#   encrypted-backup-key-1 key is the installation data key (OS
#                          credential store / 0600 key file); used
#                          for automatic + scheduled backups, which
#                          have no user present to type a passphrase.
#                          Restorable where that data key is available.

ENCRYPTION_MEMBER = "encryption.json"
ENCRYPTED_MEMBER = "encrypted.bin"
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**15, 8, 1


def _derive_key(passphrase: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        passphrase.encode(),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=32,
        maxmem=128 * 1024 * 1024,
    )


def encrypt_backup(payload: bytes, passphrase: str) -> bytes:
    if len(passphrase) < 8:
        raise BackupError("Backup passphrase must be at least 8 characters")
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    salt, nonce = os.urandom(16), os.urandom(12)
    key = _derive_key(passphrase, salt, _SCRYPT_N, _SCRYPT_R, _SCRYPT_P)
    ciphertext = AESGCM(key).encrypt(nonce, payload, b"syftnex-backup-1")
    header = {
        "app": "syftnex-hr-payroll-desktop",
        "format": "encrypted-backup-1",
        "cipher": "AES-256-GCM",
        "kdf": "scrypt",
        "n": _SCRYPT_N,
        "r": _SCRYPT_R,
        "p": _SCRYPT_P,
        "salt": base64.b64encode(salt).decode(),
        "nonce": base64.b64encode(nonce).decode(),
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(ENCRYPTION_MEMBER, json.dumps(header, indent=2))
        archive.writestr(ENCRYPTED_MEMBER, ciphertext)
    return buffer.getvalue()


_DATA_KEY_CONTEXT = "syftnex-auto-backup-1"


def encrypt_backup_with_data_key(payload: bytes) -> bytes:
    """Encrypt a backup zip with the installation data key."""
    ciphertext = encrypt_bytes(payload, _DATA_KEY_CONTEXT)
    header = {
        "app": "syftnex-hr-payroll-desktop",
        "format": "encrypted-backup-key-1",
        "cipher": "AES-256-GCM",
        "kdf": "installation-data-key",
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(ENCRYPTION_MEMBER, json.dumps(header, indent=2))
        archive.writestr(ENCRYPTED_MEMBER, ciphertext)
    return buffer.getvalue()


def backup_encryption_kind(raw: bytes) -> str | None:
    """'passphrase', 'data-key', or None for a plain backup zip."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if ENCRYPTION_MEMBER not in archive.namelist():
                return None
            header = json.loads(
                read_zip_member_capped(
                    archive,
                    archive.getinfo(ENCRYPTION_MEMBER),
                    MAX_MANIFEST_BYTES,
                )
            )
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError, RuntimeError):
        return None
    if isinstance(header, dict) and header.get("format") == "encrypted-backup-key-1":
        return "data-key"
    return "passphrase"


def is_encrypted_backup(raw: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            return ENCRYPTION_MEMBER in archive.namelist()
    except zipfile.BadZipFile:
        return False


def decrypt_backup(raw: bytes, passphrase: str | None) -> bytes:
    """Return inner backup zip bytes; BackupError on wrong passphrase.

    Data-key backups need no passphrase — the installation data key
    is used — and fail with a clear error where that key is absent.
    """
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            infos = {info.filename: info for info in archive.infolist()}
            if len(infos) > 4:
                raise BackupError("Encrypted backup file is corrupt")
            header = json.loads(
                read_zip_member_capped(
                    archive, infos[ENCRYPTION_MEMBER], MAX_MANIFEST_BYTES
                )
            )
            ciphertext = read_zip_member_capped(
                archive, infos[ENCRYPTED_MEMBER], MAX_BACKUP_BYTES + 1024
            )
        if not isinstance(header, dict) or header.get("format") not in (
            "encrypted-backup-1",
            "encrypted-backup-key-1",
        ):
            raise BackupError("Unsupported encrypted backup format")
        if len(ciphertext) > MAX_BACKUP_BYTES + 1024:
            raise BackupError("Encrypted backup file is too large")
        if header.get("format") == "encrypted-backup-key-1":
            try:
                return decrypt_bytes(ciphertext, _DATA_KEY_CONTEXT)
            except (DecryptionError, EncryptionKeyError) as exc:
                raise BackupError(
                    "This automatic backup is encrypted with the data "
                    "key of the installation that created it, and that "
                    f"key is not available here ({exc}). Restore a "
                    "passphrase backup instead."
                ) from exc
        if not passphrase:
            raise BackupError("This backup is encrypted; a passphrase is required")
        # Bound KDF params from an untrusted header (DoS guard).
        n, r, p = int(header["n"]), int(header["r"]), int(header["p"])
        if not (
            2**10 <= n <= 2**18 and n & (n - 1) == 0 and 1 <= r <= 16 and 1 <= p <= 4
        ):
            raise BackupError("Invalid encryption parameters in backup")
        salt = base64.b64decode(header["salt"], validate=True)
        nonce = base64.b64decode(header["nonce"], validate=True)
        if len(salt) != 16 or len(nonce) != 12:
            raise BackupError("Invalid encryption parameters in backup")
    except BackupError:
        raise
    except (
        zipfile.BadZipFile,
        KeyError,
        TypeError,
        ValueError,
        json.JSONDecodeError,
    ) as exc:
        raise BackupError("Encrypted backup file is corrupt") from exc
    key = _derive_key(passphrase, salt, n, r, p)
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, b"syftnex-backup-1")
    except (InvalidTag, ValueError) as exc:
        raise BackupError(
            "Wrong backup passphrase or corrupted encrypted backup"
        ) from exc
