"""Backup, scheduled backup, restore and the export bundle.

Split out of the former payroll_routes god module; routes, order and
behaviour are unchanged (payroll_routes aggregates the routers).
"""

import io
import json
import zipfile
from pathlib import Path
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Response,
    UploadFile,
)
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (
    ApiModel,
    DomainError,
    SessionDep,
    UserDep,
    company_dict,
    get_current_user,
    require_company,
    require_permission,
)
from app.api.report_routes import REPORTS, _csv_bytes, _report_data
from app.api.schemas import (
    BackupConfigOut,
    BackupStatusOut,
)
from app.core.config import get_settings
from app.core.fsperms import ensure_private_dir, write_private_bytes
from app.core.paths import data_dir, files_dir
from app.db.compat import ensure_schema_columns, stamp_schema_version
from app.db.encrypted_types import encrypt_plaintext_columns
from app.db.models import (
    Attendance,
    Employee,
    SessionToken,
    User,
    utcnow,
)
from app.db.session import Base, SessionLocal, engine, restrict_database_files
from app.services.audit import record_audit
from app.services.backup import (
    MAX_BACKUP_BYTES,
    BackupConfig,
    BackupError,
    BackupStatus,
    backup_config,
    backup_status,
    db_path,
    decrypt_backup,
    encrypt_backup,
    encrypt_backup_with_data_key,
    is_encrypted_backup,
    make_backup_bytes,
    record_backup,
    safety_backup_path,
    save_backup_to_destination,
    set_backup_config,
    stage_files_dir,
    verify_backup_bytes,
    write_verified_backup,
)
from app.services.notifications import (
    notify,
    resolve_backup_due_notifications,
)

router = APIRouter(
    prefix="/api", tags=["payroll"], dependencies=[Depends(get_current_user)]
)


# ---------------------------------------------------------------- backup
# FR-DATA-002/003/004/005/007: full backup = database + data/files with
# manifest SHA-256 checksums; optional passphrase encryption
# (AES-256-GCM + scrypt, passphrase never stored); scheduled/prompted
# config with optional external destination folder; restore validates
# fully before touching current data and takes a safety backup first.


@router.get("/backup/status", response_model=BackupStatusOut)
def get_backup_status(user: UserDep, session: SessionDep) -> BackupStatus:
    """Prompted/scheduled backup status for the frontend (FR-DATA-003)."""
    return backup_status(session)


@router.get("/backup/config", response_model=BackupConfigOut)
def get_backup_config(
    user: Annotated[User, Depends(require_permission("backup.config"))],
    session: SessionDep,
) -> BackupConfig:
    return backup_config(session)


class BackupConfigIn(ApiModel):
    interval_days: int = Field(default=7, ge=1, le=365)
    destination_dir: str | None = Field(default=None, max_length=1000)
    enabled: bool = True


@router.put("/backup/config", response_model=BackupConfigOut)
def put_backup_config(
    body: BackupConfigIn,
    user: Annotated[User, Depends(require_permission("backup.config"))],
    session: SessionDep,
) -> BackupConfig:
    try:
        config = set_backup_config(
            session,
            interval_days=body.interval_days,
            destination_dir=body.destination_dir,
            enabled=body.enabled,
        )
    except BackupError as exc:
        raise DomainError(422, "invalid_backup_config", str(exc)) from exc
    record_audit(
        session,
        user,
        action="settings.backup_config",
        entity_type="backup",
        summary=(
            f"Scheduled backup settings updated: every "
            f"{body.interval_days} day(s), "
            f"{'enabled' if body.enabled else 'disabled'}"
            + (", destination folder set" if body.destination_dir else "")
        ),
    )
    session.commit()
    return config


class BackupCreateIn(ApiModel):
    passphrase: str | None = Field(default=None, max_length=1024)


def _build_backup(session: Session, passphrase: str | None) -> tuple[bytes, str]:
    """Verified full backup, encrypted when a passphrase is supplied."""
    payload = make_backup_bytes(session=session)
    verify_backup_bytes(payload)
    stamp = utcnow().strftime("%Y%m%d-%H%M%S")
    if passphrase:
        return encrypt_backup(payload, passphrase), f"syftnex-backup-{stamp}.zip.enc"
    return payload, f"syftnex-backup-{stamp}.zip"


@router.post("/backup")
def create_backup(
    user: Annotated[User, Depends(require_permission("backup.create"))],
    session: SessionDep,
    body: BackupCreateIn | None = None,
) -> Response:
    """Download a full backup (optional passphrase encryption).

    The user chooses the download destination (e.g. external drive) in
    the browser save dialog; if a scheduled-backup destination folder
    is configured, a verified copy is also saved there.
    """
    passphrase = body.passphrase if body else None
    try:
        payload, filename = _build_backup(session, passphrase)
        saved_to = None
        destination = backup_config(session)["destination_dir"]
        if destination:
            # The download is the user's explicit choice (plain zip
            # when no passphrase was given), but the automatic copy
            # in the destination folder is always encrypted: with
            # the passphrase when supplied, else the data key.
            if passphrase:
                copy_payload, copy_name = payload, filename
            else:
                copy_payload = encrypt_backup_with_data_key(payload)
                copy_name = filename + ".enc"
            saved_to = str(
                save_backup_to_destination(copy_payload, copy_name, destination)
            )
    except BackupError as exc:
        raise DomainError(500, "backup_failed", str(exc)) from exc
    record_backup(session)
    resolve_backup_due_notifications(session)
    record_audit(
        session,
        user,
        action="backup.create",
        entity_type="backup",
        entity_id=filename,
        summary=(
            f"Full backup created ({filename}"
            + (", passphrase-encrypted" if passphrase else "")
            + (", copy saved to destination folder" if saved_to else "")
            + ")"
        ),
    )
    session.commit()
    headers = {
        "Content-Disposition": f"attachment; filename={filename}",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }
    if saved_to:
        headers["X-Backup-Saved-To"] = saved_to
    return Response(content=payload, media_type="application/zip", headers=headers)


class ScheduledBackupIn(ApiModel):
    force: bool = False


@router.post("/backup/scheduled")
def run_scheduled_backup(
    user: Annotated[User, Depends(require_permission("backup.config"))],
    session: SessionDep,
    body: ScheduledBackupIn | None = None,
) -> dict:
    """Write a backup to the configured destination folder when due.

    For the desktop shell / OS scheduler / frontend prompt to call.
    Scheduled copies are encrypted with the installation data key
    (the passphrase is never stored, so it cannot be used here).
    """
    config = backup_config(session)
    if not config["destination_dir"]:
        raise DomainError(
            422,
            "backup_destination_not_configured",
            "Set a backup destination folder in backup config first",
        )
    status = backup_status(session)
    if not status["backup_due"] and not (body and body.force):
        return {"ok": True, "skipped": True, "reason": "not_due", **status}
    try:
        payload, filename = _build_backup(session, None)
        payload = encrypt_backup_with_data_key(payload)
        filename = filename + ".enc"
        saved_to = save_backup_to_destination(
            payload, filename, config["destination_dir"]
        )
    except BackupError as exc:
        raise DomainError(500, "backup_failed", str(exc)) from exc
    record_backup(session)
    resolve_backup_due_notifications(session)
    notify(
        session,
        kind="backup_scheduled",
        title="Scheduled backup saved",
        body=f"A scheduled backup was saved to {saved_to}.",
        view="settings",
        entity_type="backup",
    )
    record_audit(
        session,
        user,
        action="backup.scheduled_create",
        entity_type="backup",
        entity_id=filename,
        summary=(
            "Scheduled backup (data-key encrypted) saved to the "
            f"destination folder ({filename})"
        ),
    )
    session.commit()
    return {
        "ok": True,
        "skipped": False,
        "saved_to": str(saved_to),
        **backup_status(session),
    }


@router.post("/backup/restore")
async def restore_backup(
    file: Annotated[UploadFile, File()],
    user: Annotated[User, Depends(require_permission("backup.restore"))],
    session: SessionDep,
    confirm: Annotated[str, Form()] = "",
    passphrase: Annotated[str, Form()] = "",
) -> dict:
    """Restore a verified backup atomically, with rollback.

    The request runs under the exclusive restore lock (see
    ``app.main``): no other request reads or writes while the
    database/files swap happens. Validation (members, checksums,
    integrity, required tables/columns, schema version) and the
    safety backup happen before current data is touched. The swap
    keeps the previous database and files directory aside until the
    restored database is migrated additively, its sessions are
    invalidated, and the audit entry is written; any failure in
    between rolls the previous data back into place.
    """
    if confirm.lower() not in ("true", "1", "yes"):
        raise DomainError(
            422, "confirmation_required", "Set confirm=true to restore a backup"
        )
    raw = await file.read(MAX_BACKUP_BYTES + 1_000_001)
    if len(raw) > MAX_BACKUP_BYTES + 1_000_000:
        raise DomainError(422, "invalid_backup", "Backup file is too large")
    try:
        if is_encrypted_backup(raw):
            raw = decrypt_backup(raw, passphrase or None)
        _manifest, db_bytes, files = verify_backup_bytes(raw)
    except BackupError as exc:
        raise DomainError(422, "invalid_backup", str(exc)) from exc
    # Safety backup of current data first (FR-DATA-004).
    safety_path = safety_backup_path()
    try:
        safety_path = write_verified_backup(safety_path, session=session)
    except BackupError as exc:
        raise DomainError(
            500, "backup_failed", f"Safety backup failed, restore aborted: {exc}"
        ) from exc
    actor_username, actor_role = user.username, user.role
    path = db_path()
    ensure_private_dir(path.parent)
    # Stage both halves before swapping anything.
    import shutil
    import uuid

    token = uuid.uuid4().hex
    staging_db = path.parent / f".restore-{token}.db"
    write_private_bytes(staging_db, db_bytes)
    try:
        staging_files = stage_files_dir(files)
    except BackupError as exc:
        staging_db.unlink(missing_ok=True)
        raise DomainError(422, "invalid_backup", str(exc)) from exc
    old_db = path.parent / f".pre-restore-{token}.db"
    old_files = data_dir() / f".files-pre-restore-{token}"
    files_root = files_dir()
    session.close()
    engine.dispose()
    try:
        for suffix in ("-wal", "-shm"):
            Path(str(path) + suffix).unlink(missing_ok=True)
        if path.exists():
            path.replace(old_db)
        staging_db.replace(path)
        if files_root.exists():
            files_root.replace(old_files)
        staging_files.replace(files_root)
        engine.dispose()
        # Older backups may predate newer schema; add additively,
        # then stamp the current schema version.
        Base.metadata.create_all(engine)
        ensure_schema_columns(engine)
        # Backup copies carry sensitive columns decrypted (portable);
        # re-encrypt them under this installation's data key before
        # anyone signs in. Failure rolls the restore back.
        encrypt_plaintext_columns(engine)
        stamp_schema_version(engine)
        restrict_database_files(get_settings().database_url)
        with SessionLocal() as restored:
            # Restored session tokens must never resurrect old
            # sessions: everyone signs in again after a restore.
            restored.query(SessionToken).delete()
            actor = restored.scalar(select(User).where(User.username == actor_username))
            record_audit(
                restored,
                actor,
                actor_username=actor_username,
                actor_role=actor_role,
                action="backup.restore",
                entity_type="backup",
                summary=(
                    "Backup restored; safety backup of the previous data "
                    f"kept as {safety_path.name}; all sessions invalidated"
                ),
            )
            restored.commit()
        engine.dispose()
    except Exception as exc:
        # Roll the previous database and files back into place.
        engine.dispose()
        try:
            for suffix in ("", "-wal", "-shm"):
                Path(str(path) + suffix).unlink(missing_ok=True)
            if old_db.exists():
                old_db.replace(path)
            if files_root.exists():
                shutil.rmtree(files_root, ignore_errors=True)
            if old_files.exists():
                old_files.replace(files_root)
        finally:
            engine.dispose()
            staging_db.unlink(missing_ok=True)
            shutil.rmtree(staging_files, ignore_errors=True)
        raise DomainError(
            500,
            "restore_failed_rolled_back",
            "Restore failed and the previous data was put back. "
            f"Safety backup kept as {safety_path.name}.",
        ) from exc
    # Success: drop the pre-restore copies (the verified safety
    # backup remains the recovery point).
    old_db.unlink(missing_ok=True)
    shutil.rmtree(old_files, ignore_errors=True)
    return {
        "ok": True,
        "safety_backup": str(safety_path),
        "sessions_invalidated": True,
    }


@router.get("/export/all.zip")
def export_all(
    user: Annotated[User, Depends(require_permission("export.all"))],
    session: SessionDep,
) -> Response:
    company = require_company(session)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(REPORTS - {"attendance-summary"}):
            headers, rows = _report_data(
                session, name, None, None, None, include_sensitive=True
            )
            archive.writestr(f"{name}.csv", _csv_bytes(headers, rows))
        # Attendance raw export (all dates) instead of a single month.
        att_rows = []
        for row in session.scalars(select(Attendance).order_by(Attendance.date)).all():
            emp = session.get(Employee, row.employee_id)
            att_rows.append(
                [
                    row.date.isoformat(),
                    emp.code if emp else "",
                    emp.name if emp else "",
                    row.status,
                    row.note or "",
                ]
            )
        archive.writestr(
            "attendance.csv",
            _csv_bytes(["date", "code", "name", "status", "note"], att_rows),
        )
        archive.writestr("company.json", json.dumps(company_dict(company), indent=2))
    record_audit(
        session,
        user,
        action="data.export_all",
        entity_type="export",
        summary="All-data export (ZIP of CSV reports) downloaded",
    )
    session.commit()
    return Response(
        content=buffer.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": "attachment; filename=syftnex-export.zip",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
