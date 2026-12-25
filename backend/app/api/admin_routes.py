"""Administrator-only routes: local users and signed
manual updates."""

import logging
import webbrowser
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import __version__
from app.api.deps import (
    ApiModel,
    DomainError,
    LimitParam,
    OffsetParam,
    SessionDep,
    conflict,
    get_current_user,
    not_found,
    require_permission,
    user_dict,
)
from app.api.schemas import OkOut, UserListOut, UserOut
from app.core.config import get_settings
from app.core.paths import backups_dir, data_dir, ensure_data_dirs
from app.core.security import hash_password
from app.db.models import AppMeta, SessionToken, User, utcnow
from app.migrate import run_alembic_upgrade
from app.services.audit import record_audit
from app.services.backup import BackupError, write_verified_backup
from app.services.update import (
    MAX_PACKAGE_BYTES,
    UpdateError,
    stage_update_payload,
    verify_update_package,
)

router = APIRouter(
    prefix="/api", tags=["admin"], dependencies=[Depends(get_current_user)]
)
CURRENT_VERSION = __version__
UPGRADE_URL = "https://syftnex.com/product/hr-payroll/"
logger = logging.getLogger("syftnex")


def _admin_count(session: Session) -> int:
    return session.scalar(select(func.count(User.id)).where(User.role == "admin")) or 0


def _revoke_sessions(session: Session, user_id: int) -> None:
    for row in session.scalars(
        select(SessionToken).where(SessionToken.user_id == user_id)
    ).all():
        session.delete(row)


@router.get("/users", response_model=UserListOut)
def list_users(
    user: Annotated[User, Depends(require_permission("users.manage"))],
    session: SessionDep,
    limit: LimitParam = 500,
    offset: OffsetParam = 0,
) -> dict:
    total = session.scalar(select(func.count(User.id))) or 0
    rows = session.scalars(
        select(User).order_by(User.username, User.id).limit(limit).offset(offset)
    ).all()
    return {"items": [user_dict(row) for row in rows], "total": total}


class UserCreateIn(ApiModel):
    username: str = Field(min_length=1, max_length=100)
    display_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8, max_length=200)
    role: Literal["admin", "operator"] = "operator"


@router.post("/users", status_code=201, response_model=UserOut)
def create_user(
    body: UserCreateIn,
    user: Annotated[User, Depends(require_permission("users.manage"))],
    session: SessionDep,
) -> dict:
    username = body.username.strip()
    if not username or not body.display_name.strip():
        raise DomainError(422, "validation_error", "Names must not be blank")
    if session.scalar(select(User).where(User.username == username)):
        raise conflict(f"Username {username} already exists", "duplicate_username")
    created = User(
        username=username,
        display_name=body.display_name.strip(),
        password_hash=hash_password(body.password),
        role=body.role,
    )
    session.add(created)
    session.flush()
    record_audit(
        session,
        user,
        action="user.create",
        entity_type="user",
        entity_id=created.id,
        summary=(
            f"User {created.username} ({created.display_name}) created "
            f"with role {created.role}"
        ),
    )
    session.commit()
    return user_dict(created)


class UserUpdateIn(ApiModel):
    display_name: str | None = Field(default=None, max_length=200)
    role: Literal["admin", "operator"] | None = None
    password: str | None = Field(default=None, min_length=8, max_length=200)


@router.put("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    body: UserUpdateIn,
    user: Annotated[User, Depends(require_permission("users.manage"))],
    session: SessionDep,
) -> dict:
    target = session.get(User, user_id)
    if target is None:
        raise not_found("User")
    previous_role = target.role
    if body.role is not None:
        if (
            target.role == "admin"
            and body.role != "admin"
            and _admin_count(session) <= 1
        ):
            raise conflict("Cannot demote the last administrator", "last_admin")
        target.role = body.role
    if body.display_name is not None:
        if not body.display_name.strip():
            raise DomainError(422, "validation_error", "Display name must not be blank")
        target.display_name = body.display_name.strip()
    if body.password:
        target.password_hash = hash_password(body.password)
    if body.role is not None or body.password:
        _revoke_sessions(session, target.id)
    if body.role is not None and body.role != previous_role:
        record_audit(
            session,
            user,
            action="user.role_change",
            entity_type="user",
            entity_id=target.id,
            summary=(
                f"Role of user {target.username} changed "
                f"from {previous_role} to {body.role}"
            ),
        )
    elif body.display_name is not None or body.password:
        record_audit(
            session,
            user,
            action="user.update",
            entity_type="user",
            entity_id=target.id,
            summary=(
                f"User {target.username} updated"
                + (" (password reset)" if body.password else "")
            ),
        )
    session.commit()
    return user_dict(target)


@router.delete("/users/{user_id}", response_model=OkOut)
def delete_user(
    user_id: int,
    user: Annotated[User, Depends(require_permission("users.manage"))],
    session: SessionDep,
) -> dict:
    target = session.get(User, user_id)
    if target is None:
        raise not_found("User")
    if target.id == user.id:
        raise conflict("You cannot delete your own account", "delete_self")
    if target.role == "admin" and _admin_count(session) <= 1:
        raise conflict("Cannot delete the last administrator", "last_admin")
    _revoke_sessions(session, target.id)
    record_audit(
        session,
        user,
        action="user.delete",
        entity_type="user",
        entity_id=target.id,
        summary=f"User {target.username} ({target.role}) deleted",
    )
    session.delete(target)
    session.commit()
    return {"ok": True}




def _meta(session: Session, key: str) -> str | None:
    row = session.get(AppMeta, key)
    return row.value if row else None


@router.post("/upgrade/open")
def open_upgrade_page(
    user: Annotated[User, Depends(get_current_user)],
) -> dict:
    """Open the full-product page in the system browser.

    The UI runs in the desktop webview, where window.open does not
    reach the user's browser, so the backend opens the fixed URL.
    The address is never taken from the request.
    """
    opened = False
    try:
        opened = bool(webbrowser.open_new_tab(UPGRADE_URL))
    except Exception:  # no browser available on this machine
        logger.warning("Could not open the upgrade page", exc_info=True)
    return {"opened": opened, "url": UPGRADE_URL}


@router.get("/update/status")
def update_status(
    user: Annotated[User, Depends(require_permission("update.manage"))],
    session: SessionDep,
) -> dict:
    return {
        "current_version": CURRENT_VERSION,
        "public_key_configured": bool(get_settings().update_public_key),
        "staged_version": _meta(session, "update_staged_version"),
        "staged_at": _meta(session, "update_staged_at"),
    }


@router.post("/update/check-online")
def check_online_update(
    user: Annotated[User, Depends(require_permission("update.manage"))],
    session: SessionDep,
) -> dict:
    """Ask the desktop shell to check GitHub Releases for an update.

    The web UI is served by this backend and has no Tauri IPC, so the
    request is a flag file in the data directory that the shell polls;
    the shell shows the native install prompt. One click in Settings,
    one confirmation in the prompt, then download + install + restart.
    """
    flag = data_dir() / "update-check.request"
    flag.parent.mkdir(parents=True, exist_ok=True)
    flag.write_text("check\n", encoding="utf-8")
    record_audit(
        session,
        user,
        action="update.check",
        entity_type="update",
        entity_id=CURRENT_VERSION,
        summary="Online update check requested",
    )
    session.commit()
    return {"requested": True, "current_version": CURRENT_VERSION}


@router.post("/update/verify")
async def verify_update(
    file: Annotated[UploadFile, File()],
    user: Annotated[User, Depends(require_permission("update.manage"))],
    session: SessionDep,
) -> dict:
    raw = await file.read(MAX_PACKAGE_BYTES + 1)
    if len(raw) > MAX_PACKAGE_BYTES:
        raise DomainError(422, "invalid_update", "Update package is too large")
    try:
        manifest, payload = verify_update_package(
            raw,
            get_settings().update_public_key,
            current_version=CURRENT_VERSION,
            staged_version=_meta(session, "update_staged_version"),
        )
    except UpdateError as exc:
        raise DomainError(422, "invalid_update", str(exc)) from exc
    record_audit(
        session,
        user,
        action="update.verify",
        entity_type="update",
        entity_id=str(manifest["version"]),
        summary=f"Update package {manifest['version']} verified",
    )
    session.commit()
    return {
        "ok": True,
        "version": manifest["version"],
        "release_notes": manifest.get("release_notes"),
        "files": sorted(payload),
    }


@router.post("/update/apply")
async def apply_update(
    file: Annotated[UploadFile, File()],
    user: Annotated[User, Depends(require_permission("update.manage"))],
    session: SessionDep,
    confirm: Annotated[str, Form()] = "",
) -> dict:
    """Verify signature, verified backup, stage payload, migrate.

    On any failure after the backup, customer data is preserved and
    the pre-update backup remains in data/backups.
    Program-file replacement + restart is the shell/installer's step.
    """
    if confirm.lower() not in ("true", "1", "yes"):
        raise DomainError(
            422, "confirmation_required", "Set confirm=true to apply the update"
        )
    raw = await file.read(MAX_PACKAGE_BYTES + 1)
    if len(raw) > MAX_PACKAGE_BYTES:
        raise DomainError(422, "invalid_update", "Update package is too large")
    try:
        manifest, payload = verify_update_package(
            raw,
            get_settings().update_public_key,
            current_version=CURRENT_VERSION,
            staged_version=_meta(session, "update_staged_version"),
        )
    except UpdateError as exc:
        raise DomainError(422, "invalid_update", str(exc)) from exc
    ensure_data_dirs()
    stamp = utcnow().strftime("%Y%m%d-%H%M%S")
    backup_path = backups_dir() / f"pre-update-backup-{stamp}.zip.enc"
    try:
        backup_path = write_verified_backup(backup_path, session=session)
    except BackupError as exc:
        raise DomainError(
            500,
            "backup_failed",
            f"Verified pre-update backup failed, update aborted: {exc}",
        ) from exc
    try:
        staged_to = stage_update_payload(
            str(manifest["version"]), payload, data_dir() / "updates"
        )
        run_alembic_upgrade("head")
    except Exception as exc:
        # Detail (paths/SQL) stays in the local log, not the response.
        logger.exception("Update apply failed; backup at %s", backup_path)
        raise DomainError(
            500,
            "update_failed",
            "Update failed; your data was not deleted or reset. "
            "Verified pre-update backup preserved in the backups folder.",
        ) from exc
    for key, value in (
        ("update_staged_version", str(manifest["version"])),
        ("update_staged_at", utcnow().isoformat() + "Z"),
    ):
        row = session.get(AppMeta, key)
        if row is None:
            session.add(AppMeta(key=key, value=value))
        else:
            row.value = value
    record_audit(
        session,
        user,
        action="update.apply",
        entity_type="update",
        entity_id=str(manifest["version"]),
        summary=(
            f"Signed update {manifest['version']} staged; "
            "restart required to replace program files"
        ),
    )
    session.commit()
    return {
        "ok": True,
        "version": manifest["version"],
        "staged_to": str(staged_to),
        "safety_backup": str(backup_path),
        "restart_required": True,
        "note": (
            "Payload staged and database migrated. The desktop shell/"
            "installer replaces program files and restarts the app."
        ),
    }
