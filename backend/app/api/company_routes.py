"""Company profile/settings endpoints.

Split out of the former ``core_routes`` module without behaviour
change. The company logo endpoints live in ``company_logo_routes``
so route registration order matches the original module.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import Field, field_validator

from app.api.core_common import (
    _validate_currency,
    _validate_timezone,
    _validate_working_days,
)
from app.api.deps import (
    ApiModel,
    DomainError,
    SessionDep,
    UserDep,
    company_dict,
    require_company,
    require_permission,
)
from app.api.schemas import CompanyOut
from app.db.models import User
from app.services.audit import record_audit

router = APIRouter(prefix="/api", tags=["core"])


class CompanyIn(ApiModel):
    # Absent = unchanged; explicit null clears the nullable contact
    # fields and is rejected for the rest (see put_company).
    name: str | None = Field(default=None, max_length=200)
    address: str | None = Field(default=None, max_length=500)
    phone: str | None = Field(default=None, max_length=50)
    email: str | None = Field(default=None, max_length=200)
    currency: str | None = Field(default=None, max_length=3)
    timezone: str | None = Field(default=None, max_length=64)
    working_days: list[int] | None = Field(default=None, max_length=7)
    unpaid_divisor_days: int | None = Field(default=None, ge=1, le=366)
    auto_lock_minutes: int | None = Field(default=None, ge=0, le=1440)
    payroll_period: Literal["monthly"] | None = None
    unpaid_leave_day_count: Literal["working", "calendar"] | None = None

    @field_validator("currency")
    @classmethod
    def _currency(cls, value: str | None) -> str | None:
        return None if value is None else _validate_currency(value)

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, value: str | None) -> str | None:
        return None if value is None else _validate_timezone(value)

    @field_validator("working_days")
    @classmethod
    def _working_days(cls, value: list[int] | None) -> list[int] | None:
        return None if value is None else _validate_working_days(value)


@router.get("/company", response_model=CompanyOut)
def get_company(
    user: UserDep,
    session: SessionDep,
) -> dict:
    return company_dict(require_company(session))


@router.put("/company", response_model=CompanyOut)
def put_company(
    body: CompanyIn,
    user: Annotated[User, Depends(require_permission("company.settings"))],
    session: SessionDep,
) -> dict:
    company = require_company(session)
    data = body.model_dump(exclude_unset=True)
    clearable = {"address", "phone", "email"}
    for key, value in data.items():
        if value is None and key not in clearable:
            raise DomainError(422, "validation_error", f"{key} must not be null")
        if key == "name" and not str(value).strip():
            raise DomainError(422, "validation_error", "name must not be blank")
    if "working_days" in data:
        company.working_days = data.pop("working_days")
    if isinstance(data.get("name"), str):
        data["name"] = data["name"].strip()
    changed = sorted(body.model_dump(exclude_unset=True))
    for key, value in data.items():
        setattr(company, key, value)
    record_audit(
        session,
        user,
        action="settings.company_update",
        entity_type="company",
        entity_id=company.id,
        summary=(
            f"Company settings updated ({', '.join(changed) or 'no fields'}) "
            f"for '{company.name}'"
        ),
    )
    session.commit()
    return company_dict(company)
