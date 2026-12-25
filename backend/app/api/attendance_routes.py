"""Attendance recording and summaries."""

from datetime import date
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    Query,
)
from pydantic import Field
from sqlalchemy import select

from app.api.deps import (
    ApiModel,
    DomainError,
    LimitParam,
    OffsetParam,
    SessionDep,
    company_today,
    ensure_permission,
    get_current_user,
    month_bounds,
    require_permission,
)
from app.api.people_common import (
    ATTENDANCE_STATUSES,
    _get_employee,
)
from app.db.models import (
    Attendance,
    AttendanceAudit,
    Employee,
    User,
)
from app.services.audit import record_audit
from app.services.notifications import notify

# Router-level authentication: a new route here is authenticated by
# default (default deny), not by remembering a per-route dependency.
router = APIRouter(
    prefix="/api", tags=["people"], dependencies=[Depends(get_current_user)]
)


def _normalise_status(value: str) -> str:
    status = value.strip().lower().replace(" ", "_").replace("-", "_")
    if status not in ATTENDANCE_STATUSES:
        raise DomainError(
            422,
            "invalid_attendance_status",
            "status must be present/absent/half_day/leave/holiday",
        )
    return status


@router.get("/attendance")
def get_attendance(
    user: Annotated[User, Depends(require_permission("attendance.view"))],
    session: SessionDep,
    date_: Annotated[date | None, Query(alias="date")] = None,
) -> dict:
    day = date_ or company_today(session)
    employees = session.scalars(
        select(Employee)
        .where(Employee.status == "active")
        .order_by(Employee.name, Employee.id)
    ).all()
    records = {
        row.employee_id: row
        for row in session.scalars(
            select(Attendance).where(Attendance.date == day)
        ).all()
    }
    return {
        "date": day.isoformat(),
        "items": [
            {
                "employee_id": emp.id,
                "employee_name": emp.name,
                "code": emp.code,
                "status": records[emp.id].status if emp.id in records else None,
                "note": records[emp.id].note if emp.id in records else None,
            }
            for emp in employees
        ],
    }


class AttendanceEntry(ApiModel):
    employee_id: int
    status: str = Field(max_length=20)
    note: str | None = Field(default=None, max_length=500)
    reason: str | None = Field(default=None, max_length=500)


class AttendanceBulkIn(ApiModel):
    date: date
    entries: list[AttendanceEntry] = Field(max_length=1000)


@router.post("/attendance/bulk")
def bulk_attendance(
    body: AttendanceBulkIn,
    user: Annotated[User, Depends(require_permission("attendance.record"))],
    session: SessionDep,
) -> dict:
    # Validate every entry before mutating anything (bulk rule), so a
    # bad row cannot leave a half-saved day or duplicate-row conflict.
    seen: set[int] = set()
    prepared: list[tuple[AttendanceEntry, str, Attendance | None]] = []
    for entry in body.entries:
        if entry.employee_id in seen:
            raise DomainError(
                422,
                "duplicate_attendance_entry",
                f"Duplicate attendance entry for employee {entry.employee_id}",
            )
        seen.add(entry.employee_id)
        _get_employee(session, entry.employee_id)
        status = _normalise_status(entry.status)
        existing = session.scalar(
            select(Attendance).where(
                Attendance.employee_id == entry.employee_id,
                Attendance.date == body.date,
            )
        )
        if (
            existing is not None
            and existing.status != status
            and not (entry.reason or "").strip()
        ):
            raise DomainError(
                422,
                "correction_reason_required",
                "Provide a reason when correcting saved attendance",
            )
        prepared.append((entry, status, existing))
    if any(
        existing is not None and existing.status != status
        for _entry, status, existing in prepared
    ):
        ensure_permission(session, user, "attendance.correct")
    saved = 0
    corrections: list[str] = []
    for entry, status, existing in prepared:
        if existing is None:
            session.add(
                Attendance(
                    employee_id=entry.employee_id,
                    date=body.date,
                    status=status,
                    note=entry.note,
                )
            )
        else:
            if existing.status != status:
                employee = session.get(Employee, entry.employee_id)
                corrections.append(
                    f"{employee.name if employee else entry.employee_id}: "
                    f"{existing.status} -> {status}"
                    + (f" ({entry.reason.strip()})" if entry.reason else "")
                )
                session.add(
                    AttendanceAudit(
                        employee_id=entry.employee_id,
                        date=body.date,
                        old_status=existing.status,
                        new_status=status,
                        reason=entry.reason,
                        actor=user.username,
                    )
                )
            existing.status = status
            if entry.note is not None:
                existing.note = entry.note
        saved += 1
    if corrections:
        notify(
            session,
            kind="attendance_correction",
            title="Attendance corrected",
            body=(
                f"{len(corrections)} correction(s) for "
                f"{body.date.isoformat()} by {user.username}: " + "; ".join(corrections)
            )[:1000],
            view="attendance",
            entity_type="attendance",
        )
        record_audit(
            session,
            user,
            action="attendance.correction",
            entity_type="attendance",
            entity_id=body.date.isoformat(),
            summary=(
                f"{len(corrections)} attendance correction(s) for "
                f"{body.date.isoformat()}: " + "; ".join(corrections)
            ),
        )
    session.commit()
    return {"ok": True, "saved": saved, "date": body.date.isoformat()}


@router.get("/attendance/monthly")
def monthly_attendance(
    month: str,
    user: Annotated[User, Depends(require_permission("attendance.view"))],
    session: SessionDep,
) -> dict:
    start, end = month_bounds(month)
    employees = session.scalars(
        select(Employee).order_by(Employee.name, Employee.id)
    ).all()
    rows = session.scalars(
        select(Attendance).where(Attendance.date >= start, Attendance.date < end)
    ).all()
    counts: dict[int, dict[str, int]] = {}
    for row in rows:
        bucket = counts.setdefault(
            row.employee_id,
            {"present": 0, "absent": 0, "half_day": 0, "leave": 0, "holiday": 0},
        )
        bucket[row.status] += 1
    return {
        "month": month,
        "items": [
            {
                "employee_id": emp.id,
                "employee_name": emp.name,
                **counts.get(
                    emp.id,
                    {
                        "present": 0,
                        "absent": 0,
                        "half_day": 0,
                        "leave": 0,
                        "holiday": 0,
                    },
                ),
            }
            for emp in employees
            if emp.status == "active" or emp.id in counts
        ],
    }


@router.get("/attendance/audit")
def attendance_audit(
    user: Annotated[User, Depends(require_permission("attendance.audit_view"))],
    session: SessionDep,
    employee_id: int | None = None,
    limit: LimitParam = 500,
    offset: OffsetParam = 0,
) -> dict:
    stmt = select(AttendanceAudit).order_by(
        AttendanceAudit.created_at.desc(), AttendanceAudit.id.desc()
    )
    if employee_id is not None:
        stmt = stmt.where(AttendanceAudit.employee_id == employee_id)
    rows = session.scalars(stmt.limit(limit).offset(offset)).all()
    return {
        "items": [
            {
                "id": row.id,
                "employee_id": row.employee_id,
                "date": row.date.isoformat(),
                "old_status": row.old_status,
                "new_status": row.new_status,
                "reason": row.reason,
                "actor": row.actor,
                "created_at": row.created_at.isoformat() + "Z",
            }
            for row in rows
        ]
    }
