"""Company logo upload/download/delete endpoints.

Split out of the former ``core_routes`` module without behaviour
change. Registered after the settings routes, as in the original
module (see ``core_routes``).
"""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Response, UploadFile

from app.api.deps import (
    DomainError,
    SessionDep,
    UserDep,
    company_dict,
    not_found,
    require_company,
    require_permission,
)
from app.api.schemas import CompanyOut
from app.core.fsperms import write_private_bytes
from app.core.paths import data_dir, ensure_data_dirs, files_dir
from app.db.models import User
from app.services.audit import record_audit

router = APIRouter(prefix="/api", tags=["core"])


# ------------------------------------------------------------ company logo
# FR-CMP-001: optional logo stored under data/files, included in backups,
# served only to the authenticated local user (loopback + Bearer token).
LOGO_MAX_BYTES = 2_000_000
_LOGO_TYPES = {
    b"\x89PNG\r\n\x1a\n": ("png", "image/png"),
    b"\xff\xd8\xff": ("jpg", "image/jpeg"),
}


def _sniff_logo(raw: bytes) -> tuple[str, str] | None:
    for magic, kind in _LOGO_TYPES.items():
        if raw.startswith(magic):
            return kind
    return None


@router.post("/company/logo", response_model=CompanyOut)
async def upload_company_logo(
    file: Annotated[UploadFile, File()],
    user: Annotated[User, Depends(require_permission("company.settings"))],
    session: SessionDep,
) -> dict:
    company = require_company(session)
    raw = await file.read(LOGO_MAX_BYTES + 1)
    if len(raw) > LOGO_MAX_BYTES:
        raise DomainError(422, "file_too_large", "Logo must be at most 2 MB")
    sniffed = _sniff_logo(raw)
    if sniffed is None:
        raise DomainError(422, "invalid_logo", "Logo must be a PNG or JPEG image")
    extension, content_type = sniffed
    ensure_data_dirs()
    # Replace any previous logo file (either extension).
    for old in files_dir().glob("company-logo.*"):
        old.unlink(missing_ok=True)
    target = files_dir() / f"company-logo.{extension}"
    write_private_bytes(target, raw)
    company.logo_path = f"files/company-logo.{extension}"
    company.logo_content_type = content_type
    record_audit(
        session,
        user,
        action="settings.company_logo_update",
        entity_type="company",
        entity_id=company.id,
        summary="Company logo uploaded",
    )
    session.commit()
    return company_dict(company)


@router.get("/company/logo")
def get_company_logo(user: UserDep, session: SessionDep) -> Response:
    company = require_company(session)
    if not company.logo_path:
        raise not_found("Company logo")
    path = (data_dir() / company.logo_path).resolve()
    if not path.is_relative_to(files_dir().resolve()) or not path.is_file():
        raise not_found("Company logo")
    return Response(
        content=path.read_bytes(),
        media_type=company.logo_content_type or "application/octet-stream",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/company/logo", response_model=CompanyOut)
def delete_company_logo(
    user: Annotated[User, Depends(require_permission("company.settings"))],
    session: SessionDep,
) -> dict:
    company = require_company(session)
    if company.logo_path:
        path = (data_dir() / company.logo_path).resolve()
        if path.is_relative_to(files_dir().resolve()):
            path.unlink(missing_ok=True)
    company.logo_path = None
    company.logo_content_type = None
    record_audit(
        session,
        user,
        action="settings.company_logo_delete",
        entity_type="company",
        entity_id=company.id,
        summary="Company logo removed",
    )
    session.commit()
    return company_dict(company)
