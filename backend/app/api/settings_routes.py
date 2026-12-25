"""Holiday and leave-category settings endpoints.

Split out of the former ``core_routes`` module without behaviour
change — same paths, methods, order, tags and responses.
"""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import func, select

from app.api.deps import (
    ApiModel,
    DomainError,
    LimitParam,
    OffsetParam,
    SessionDep,
    UserDep,
    conflict,
    not_found,
    require_permission,
)
from app.api.schemas import (
    HolidayListOut,
    HolidayOut,
    LeaveCategoryListOut,
    LeaveCategoryOut,
    OkOut,
)
from app.db.models import Holiday, LeaveCategory, LeaveRequest, User
from app.services.audit import record_audit

router = APIRouter(prefix="/api", tags=["core"])


class HolidayIn(ApiModel):
    date: date
    name: str = Field(min_length=1, max_length=200)


@router.get("/holidays", response_model=HolidayListOut)
def list_holidays(
    user: UserDep,
    session: SessionDep,
    limit: LimitParam = 500,
    offset: OffsetParam = 0,
) -> dict:
    total = session.scalar(select(func.count(Holiday.id))) or 0
    rows = session.scalars(
        select(Holiday).order_by(Holiday.date, Holiday.id).limit(limit).offset(offset)
    ).all()
    return {
        "items": [
            {"id": h.id, "date": h.date.isoformat(), "name": h.name} for h in rows
        ],
        "total": total,
    }


@router.post("/holidays", status_code=201, response_model=HolidayOut)
def create_holiday(
    body: HolidayIn,
    user: Annotated[User, Depends(require_permission("company.settings"))],
    session: SessionDep,
) -> dict:
    if not body.name.strip():
        raise DomainError(422, "validation_error", "Holiday name must not be blank")
    if session.scalar(select(Holiday).where(Holiday.date == body.date)):
        raise conflict("A holiday already exists on that date", "duplicate_holiday")
    holiday = Holiday(date=body.date, name=body.name.strip())
    session.add(holiday)
    session.flush()
    record_audit(
        session,
        user,
        action="settings.holiday_create",
        entity_type="holiday",
        entity_id=holiday.id,
        summary=f"Holiday '{holiday.name}' added on {holiday.date.isoformat()}",
    )
    session.commit()
    return {"id": holiday.id, "date": holiday.date.isoformat(), "name": holiday.name}


@router.delete("/holidays/{holiday_id}", response_model=OkOut)
def delete_holiday(
    holiday_id: int,
    user: Annotated[User, Depends(require_permission("company.settings"))],
    session: SessionDep,
) -> dict:
    holiday = session.get(Holiday, holiday_id)
    if holiday is None:
        raise not_found("Holiday")
    record_audit(
        session,
        user,
        action="settings.holiday_delete",
        entity_type="holiday",
        entity_id=holiday.id,
        summary=f"Holiday '{holiday.name}' on {holiday.date.isoformat()} removed",
    )
    session.delete(holiday)
    session.commit()
    return {"ok": True}


class LeaveCategoryIn(ApiModel):
    name: str = Field(min_length=1, max_length=100)
    is_paid: bool = True


def _category_dict(cat: LeaveCategory) -> dict:
    return {"id": cat.id, "name": cat.name, "is_paid": cat.is_paid}


@router.get("/leave-categories", response_model=LeaveCategoryListOut)
def list_categories(
    user: UserDep,
    session: SessionDep,
    limit: LimitParam = 500,
    offset: OffsetParam = 0,
) -> dict:
    total = session.scalar(select(func.count(LeaveCategory.id))) or 0
    rows = session.scalars(
        select(LeaveCategory)
        .order_by(LeaveCategory.name, LeaveCategory.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return {"items": [_category_dict(c) for c in rows], "total": total}


@router.post("/leave-categories", status_code=201, response_model=LeaveCategoryOut)
def create_category(
    body: LeaveCategoryIn,
    user: Annotated[User, Depends(require_permission("company.settings"))],
    session: SessionDep,
) -> dict:
    if not body.name.strip():
        raise DomainError(422, "validation_error", "Category name must not be blank")
    if session.scalar(
        select(LeaveCategory).where(LeaveCategory.name == body.name.strip())
    ):
        raise conflict("Leave category already exists", "duplicate_category")
    cat = LeaveCategory(name=body.name.strip(), is_paid=body.is_paid)
    session.add(cat)
    session.flush()
    record_audit(
        session,
        user,
        action="settings.leave_category_create",
        entity_type="leave_category",
        entity_id=cat.id,
        summary=(
            f"Leave category '{cat.name}' created "
            f"({'paid' if cat.is_paid else 'unpaid'})"
        ),
    )
    session.commit()
    return _category_dict(cat)


@router.put("/leave-categories/{category_id}", response_model=LeaveCategoryOut)
def update_category(
    category_id: int,
    body: LeaveCategoryIn,
    user: Annotated[User, Depends(require_permission("company.settings"))],
    session: SessionDep,
) -> dict:
    cat = session.get(LeaveCategory, category_id)
    if cat is None:
        raise not_found("Leave category")
    if not body.name.strip():
        raise DomainError(422, "validation_error", "Category name must not be blank")
    clash = session.scalar(
        select(LeaveCategory).where(
            LeaveCategory.name == body.name.strip(), LeaveCategory.id != category_id
        )
    )
    if clash:
        raise conflict("Leave category already exists", "duplicate_category")
    cat.name = body.name.strip()
    cat.is_paid = body.is_paid
    record_audit(
        session,
        user,
        action="settings.leave_category_update",
        entity_type="leave_category",
        entity_id=cat.id,
        summary=(
            f"Leave category '{cat.name}' updated "
            f"({'paid' if cat.is_paid else 'unpaid'})"
        ),
    )
    session.commit()
    return _category_dict(cat)


@router.delete("/leave-categories/{category_id}", response_model=OkOut)
def delete_category(
    category_id: int,
    user: Annotated[User, Depends(require_permission("company.settings"))],
    session: SessionDep,
) -> dict:
    cat = session.get(LeaveCategory, category_id)
    if cat is None:
        raise not_found("Leave category")
    in_use = session.scalar(
        select(func.count(LeaveRequest.id)).where(
            LeaveRequest.category_id == category_id
        )
    )
    if in_use:
        raise conflict("Leave category is used by leave requests", "category_in_use")
    record_audit(
        session,
        user,
        action="settings.leave_category_delete",
        entity_type="leave_category",
        entity_id=cat.id,
        summary=f"Leave category '{cat.name}' removed",
    )
    session.delete(cat)
    session.commit()
    return {"ok": True}
