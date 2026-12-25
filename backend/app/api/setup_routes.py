"""First-run setup: status, data-directory choice, company creation.

Split out of the former ``core_routes`` module without behaviour
change — same paths, methods, order, tags and responses.
"""

import shutil
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import Field, field_validator
from sqlalchemy import select

from app.api.core_common import (
    _validate_currency,
    _validate_timezone,
    _validate_working_days,
)
from app.api.deps import (
    ApiModel,
    DomainError,
    SessionDep,
    company_dict,
    conflict,
    get_optional_user,
    set_session_cookie,
    user_dict,
)
from app.api.schemas import AuthOut, SetupStatusOut
from app.core.config import get_settings, read_config_file, write_config_file
from app.core.encryption import KEY_FILE_NAME, KEY_ID_FILE_NAME
from app.core.fsperms import ensure_private_dir, write_private_bytes
from app.core.paths import data_dir, files_dir
from app.core.security import hash_password
from app.db.models import Company, LeaveCategory, User
from app.services.audit import record_audit
from app.services.backup import db_path
from app.services.sessions import issue_token

router = APIRouter(prefix="/api", tags=["core"])


class SetupIn(ApiModel):
    admin_name: str = Field(min_length=1, max_length=200)
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=8, max_length=200)
    company_name: str = Field(min_length=1, max_length=200)
    currency: str = Field(default="PKR", max_length=3)
    timezone: str = Field(default="Asia/Karachi", max_length=64)
    working_days: list[int] = Field(default=[1, 2, 3, 4, 5], max_length=7)
    unpaid_leave_day_count: Literal["working", "calendar"] = "working"
    data_dir_confirmed: bool = False
    # Optional chosen local data directory (absolute path, FR-INS-002).
    data_dir: str | None = Field(default=None, max_length=1000)

    _currency = field_validator("currency")(_validate_currency)
    _timezone = field_validator("timezone")(_validate_timezone)
    _working_days = field_validator("working_days")(_validate_working_days)


@router.get("/setup/status", response_model=SetupStatusOut)
def setup_status(
    session: SessionDep,
    user: Annotated[User | None, Depends(get_optional_user)] = None,
) -> dict:
    """Setup state without leaking installation details.

    Once setup is complete, company name and filesystem paths are
    only returned to an authenticated user. Before setup there is no
    company to leak and the wizard needs the data directory to ask
    the user to confirm it, so paths are shown then.
    """
    company = session.scalar(select(Company).order_by(Company.id))
    settings = get_settings()
    configured = read_config_file(settings.resolved_config_file).get("data_dir")
    restart_required = bool(
        configured
        and Path(str(configured)).resolve() != Path(settings.data_dir).resolve()
    )
    if company is not None and user is None:
        return {
            "setup_complete": True,
            "company_name": None,
            "data_dir": None,
            "configured_data_dir": None,
            "restart_required": restart_required,
        }
    return {
        "setup_complete": company is not None,
        "company_name": company.name if company else None,
        "data_dir": str(Path(settings.data_dir).resolve()),
        "configured_data_dir": configured,
        "restart_required": restart_required,
    }


def _apply_data_dir_choice(chosen: str | None) -> dict:
    """Validate/create the chosen data directory (FR-INS-002/003).

    The running process already has its database open, so a choice
    different from the current data directory is persisted to the
    per-user config file and applies on next launch
    (``restart_required: true``); data is not silently moved.
    """
    settings = get_settings()
    current = Path(settings.data_dir).resolve()
    if not chosen:
        return {
            "data_dir": str(current),
            "data_dir_applies": "current",
            "restart_required": False,
            "existing_database_detected": False,
        }
    path = Path(chosen.strip())
    if not path.is_absolute():
        raise DomainError(
            422, "invalid_data_dir", "Data directory must be an absolute path"
        )
    if path.exists() and not path.is_dir():
        raise DomainError(422, "invalid_data_dir", "Data directory is not a folder")
    try:
        for sub in ("", "files", "backups", "logs", "updates"):
            ensure_private_dir(path / sub)
        probe = path / ".syftnex-write-test"
        write_private_bytes(probe, b"ok")
        probe.unlink()
    except OSError as exc:
        raise DomainError(
            422, "invalid_data_dir", f"Data directory is not writable: {chosen}"
        ) from exc
    resolved = path.resolve()
    existing_db = (resolved / "hr_payroll.db").exists() and resolved != current
    write_config_file(
        {
            "data_dir": str(resolved),
            "database_url": f"sqlite:///{resolved}/hr_payroll.db",
        },
        settings.resolved_config_file,
    )
    restart = resolved != current
    return {
        "data_dir": str(resolved),
        "data_dir_applies": "next_launch" if restart else "current",
        "restart_required": restart,
        "existing_database_detected": existing_db,
    }


@router.post("/setup", status_code=201, response_model=AuthOut)
def setup(body: SetupIn, session: SessionDep, response: Response) -> dict:
    if session.scalar(select(Company.id)) is not None:
        raise conflict("Setup has already been completed", "setup_complete")
    if not body.data_dir_confirmed:
        raise DomainError(
            422, "data_dir_not_confirmed", "Confirm the local data directory first"
        )
    if not body.admin_name.strip() or not body.username.strip():
        raise DomainError(422, "validation_error", "Names must not be blank")
    if not body.company_name.strip():
        raise DomainError(422, "validation_error", "Company name must not be blank")
    data_dir_info = _apply_data_dir_choice(body.data_dir)
    company = Company(
        # Fixed id + the singleton unique index make concurrent setup
        # requests collide in the database (409), not both succeed.
        id=1,
        name=body.company_name.strip(),
        currency=body.currency,
        timezone=body.timezone,
        unpaid_leave_day_count=body.unpaid_leave_day_count,
    )
    company.working_days = body.working_days
    user = User(
        username=body.username.strip(),
        display_name=body.admin_name.strip(),
        password_hash=hash_password(body.password),
        role="admin",
    )
    session.add_all([company, user])
    session.flush()
    for name, is_paid in [
        ("Annual", True),
        ("Casual", True),
        ("Sick", True),
        ("Unpaid", False),
    ]:
        session.add(LeaveCategory(name=name, is_paid=is_paid))
    record_audit(
        session,
        user,
        action="auth.setup",
        entity_type="company",
        entity_id=company.id,
        summary=(
            f"Setup completed: company '{company.name}' created with "
            f"administrator {user.username}"
        ),
    )
    session.commit()
    token = issue_token(session, user)
    if (
        data_dir_info["restart_required"]
        and not data_dir_info["existing_database_detected"]
    ):
        # Copy the just-created database/files so the chosen directory
        # is ready on next launch; never overwrite an existing database.
        from sqlalchemy import text

        session.execute(text("PRAGMA wal_checkpoint(TRUNCATE)"))
        session.commit()
        chosen = Path(data_dir_info["data_dir"])
        source_db = db_path()
        if source_db.exists():
            write_private_bytes(chosen / "hr_payroll.db", source_db.read_bytes())
        # The copied database's encrypted columns need the same data
        # key on next launch: copy the key file / key-id alongside.
        for name in (KEY_FILE_NAME, KEY_ID_FILE_NAME):
            source_key = data_dir() / name
            if source_key.exists():
                write_private_bytes(chosen / name, source_key.read_bytes())
        if files_dir().is_dir():
            shutil.copytree(files_dir(), chosen / "files", dirs_exist_ok=True)
        data_dir_info["data_copied_to_chosen_dir"] = True
    set_session_cookie(response, token)
    return {
        "token": token,
        "user": user_dict(user, session),
        "company": company_dict(company),
        **data_dir_info,
    }
