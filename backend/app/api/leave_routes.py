"""Leave requests and balances."""

from datetime import date
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
)
from pydantic import Field
from sqlalchemy import (
    func,
    select,
)
from sqlalchemy.orm import Session

from app.api.deps import (
    ApiModel,
    DomainError,
    LimitParam,
    OffsetParam,
    SessionDep,
    conflict,
    get_current_user,
    leave_dict,
    not_found,
    require_company,
    require_permission,
)
from app.api.people_common import _get_employee
from app.api.schemas import (
    LeaveListOut,
    LeaveOut,
)
from app.db.models import (
    Employee,
    Holiday,
    LeaveCategory,
    LeaveRequest,
    User,
)
from app.services.audit import record_audit
from app.services.leave_days import count_leave_days
from app.services.notifications import notify

# Router-level authentication: a new route here is authenticated by
# default (default deny), not by remembering a per-route dependency.
router = APIRouter(
    prefix="/api", tags=["people"], dependencies=[Depends(get_current_user)]
)


class LeaveIn(ApiModel):
    employee_id: int
    category_id: int
    start_date: date
    end_date: date
    days: float | None = Field(default=None, gt=0, le=3660)
    notes: str | None = Field(default=None, max_length=1000)


@router.get("/leave/summary")
def leave_summary(
    user: Annotated[User, Depends(require_permission("leave.view"))],
    session: SessionDep,
) -> dict:
    rows = session.execute(
        select(
            LeaveRequest.employee_id,
            Employee.name,
            LeaveCategory.name,
            func.sum(LeaveRequest.days),
        )
        .join(Employee, Employee.id == LeaveRequest.employee_id)
        .join(LeaveCategory, LeaveCategory.id == LeaveRequest.category_id)
        .where(LeaveRequest.status == "approved")
        .group_by(LeaveRequest.employee_id, LeaveCategory.name)
        .order_by(Employee.name)
    ).all()
    return {
        "items": [
            {
                "employee_id": row[0],
                "employee_name": row[1],
                "category_name": row[2],
                "days": float(row[3] or 0),
            }
            for row in rows
        ]
    }


@router.get("/leave", response_model=LeaveListOut)
def list_leave(
    user: Annotated[User, Depends(require_permission("leave.view"))],
    session: SessionDep,
    status: str | None = None,
    limit: LimitParam = 500,
    offset: OffsetParam = 0,
) -> dict:
    stmt = select(LeaveRequest).order_by(
        LeaveRequest.start_date.desc(), LeaveRequest.id.desc()
    )
    if status:
        if status not in ("pending", "approved", "rejected"):
            raise DomainError(422, "invalid_status", "invalid leave status")
        stmt = stmt.where(LeaveRequest.status == status)
    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = session.scalars(stmt.limit(limit).offset(offset)).all()
    return {
        "items": [leave_dict(row, session) for row in rows],
        "total": total,
    }


def _default_leave_days(session: Session, start: date, end: date) -> float:
    """Default leave days via the shared day-count helper, using the
    company setting (working days excluding holidays, or calendar)
    — the same rule payroll uses for the unpaid deduction."""
    company = require_company(session)
    holidays = {
        row.date
        for row in session.scalars(
            select(Holiday).where(Holiday.date >= start, Holiday.date <= end)
        ).all()
    }
    return count_leave_days(
        start,
        end,
        company.unpaid_leave_day_count,
        set(company.working_days),
        holidays,
    )


@router.post("/leave", status_code=201, response_model=LeaveOut)
def create_leave(
    body: LeaveIn,
    user: Annotated[User, Depends(require_permission("leave.create"))],
    session: SessionDep,
) -> dict:
    _get_employee(session, body.employee_id)
    if session.get(LeaveCategory, body.category_id) is None:
        raise not_found("Leave category")
    if body.end_date < body.start_date:
        raise DomainError(422, "invalid_range", "end_date must be on/after start_date")
    if (body.end_date - body.start_date).days > 3660:
        raise DomainError(422, "invalid_range", "Leave range is too long")
    overlap = session.scalar(
        select(LeaveRequest).where(
            LeaveRequest.employee_id == body.employee_id,
            LeaveRequest.status.in_(["pending", "approved"]),
            LeaveRequest.start_date <= body.end_date,
            LeaveRequest.end_date >= body.start_date,
        )
    )
    if overlap is not None:
        raise conflict(
            "Leave overlaps an existing pending/approved request for this employee",
            "leave_overlap",
        )
    days = body.days or _default_leave_days(session, body.start_date, body.end_date)
    if days <= 0:
        raise DomainError(
            422,
            "invalid_leave_days",
            "Leave range contains no counted days; supply days explicitly",
        )
    req = LeaveRequest(
        employee_id=body.employee_id,
        category_id=body.category_id,
        start_date=body.start_date,
        end_date=body.end_date,
        days=days,
        status="pending",
        notes=body.notes,
    )
    session.add(req)
    session.flush()
    employee = session.get(Employee, req.employee_id)
    category = session.get(LeaveCategory, req.category_id)
    notify(
        session,
        kind="leave_pending",
        title="Leave request pending",
        body=(
            f"{employee.name if employee else 'An employee'} requested "
            f"{category.name if category else ''} leave from "
            f"{req.start_date.isoformat()} to {req.end_date.isoformat()} "
            f"({req.days:g} day(s)). Approve or reject it in Leave."
        ),
        view="leave",
        entity_type="leave_request",
        entity_id=req.id,
        dedupe_key=f"leave:{req.id}:pending",
    )
    record_audit(
        session,
        user,
        action="leave.create",
        entity_type="leave_request",
        entity_id=req.id,
        summary=(
            f"Leave request created for {employee.name if employee else req.employee_id}: "
            f"{category.name if category else ''} "
            f"{req.start_date.isoformat()} to {req.end_date.isoformat()} "
            f"({req.days:g} day(s))"
        ),
    )
    session.commit()
    return leave_dict(req, session)


def _decide_leave(leave_id: int, decision: str, session: Session, user: User) -> dict:
    req = session.get(LeaveRequest, leave_id)
    if req is None:
        raise not_found("Leave request")
    if req.status != "pending":
        raise conflict(f"Leave request is already {req.status}", "leave_decided")
    if decision == "approved":
        overlap = session.scalar(
            select(LeaveRequest).where(
                LeaveRequest.employee_id == req.employee_id,
                LeaveRequest.id != req.id,
                LeaveRequest.status == "approved",
                LeaveRequest.start_date <= req.end_date,
                LeaveRequest.end_date >= req.start_date,
            )
        )
        if overlap is not None:
            raise conflict("Leave overlaps an approved request", "leave_overlap")
    req.status = decision
    session.flush()
    employee = session.get(Employee, req.employee_id)
    category = session.get(LeaveCategory, req.category_id)
    notify(
        session,
        kind=f"leave_{decision}",
        title=f"Leave request {decision}",
        body=(
            f"{employee.name if employee else 'An employee'}'s "
            f"{category.name if category else ''} leave from "
            f"{req.start_date.isoformat()} to {req.end_date.isoformat()} "
            f"was {decision}."
        ),
        view="leave",
        entity_type="leave_request",
        entity_id=req.id,
        dedupe_key=f"leave:{req.id}:{decision}",
    )
    record_audit(
        session,
        user,
        action=f"leave.{'approve' if decision == 'approved' else 'reject'}",
        entity_type="leave_request",
        entity_id=req.id,
        summary=(
            f"Leave request {decision} for "
            f"{employee.name if employee else req.employee_id}: "
            f"{category.name if category else ''} "
            f"{req.start_date.isoformat()} to {req.end_date.isoformat()}"
        ),
    )
    session.commit()
    return leave_dict(req, session)


@router.post("/leave/{leave_id}/approve", response_model=LeaveOut)
def approve_leave(
    leave_id: int,
    user: Annotated[User, Depends(require_permission("leave.decide"))],
    session: SessionDep,
) -> dict:
    return _decide_leave(leave_id, "approved", session, user)


@router.post("/leave/{leave_id}/reject", response_model=LeaveOut)
def reject_leave(
    leave_id: int,
    user: Annotated[User, Depends(require_permission("leave.decide"))],
    session: SessionDep,
) -> dict:
    return _decide_leave(leave_id, "rejected", session, user)
