"""Dashboard summary endpoint.

Split out of the former ``core_routes`` module without behaviour
change, including the field-level payroll.view gating.
"""

from fastapi import APIRouter
from sqlalchemy import func, select

from app.api.deps import SessionDep, UserDep, active_employee_count, company_today
from app.api.schemas import DashboardOut
from app.db.models import (
    EMPLOYEE_LIMIT,
    Attendance,
    Company,
    LeaveRequest,
    PayrollRun,
)
from app.services.backup import backup_status
from app.services.permissions import has_permission

router = APIRouter(prefix="/api", tags=["core"])


@router.get("/dashboard", response_model=DashboardOut)
def dashboard(
    user: UserDep,
    session: SessionDep,
) -> dict:
    today = company_today(session)
    company = session.scalar(select(Company).order_by(Company.id))
    present = (
        session.scalar(
            select(func.count(Attendance.id)).where(
                Attendance.date == today, Attendance.status == "present"
            )
        )
        or 0
    )
    on_leave = (
        session.scalar(
            select(func.count(LeaveRequest.id)).where(
                LeaveRequest.status == "approved",
                LeaveRequest.start_date <= today,
                LeaveRequest.end_date >= today,
            )
        )
        or 0
    )
    pending = (
        session.scalar(
            select(func.count(LeaveRequest.id)).where(LeaveRequest.status == "pending")
        )
        or 0
    )
    latest = session.scalar(
        select(PayrollRun).order_by(PayrollRun.month.desc(), PayrollRun.id.desc())
    )
    # Field-level gating: a revoked payroll.view must not leak the
    # net total through the dashboard summary. (Backup prompt signal
    # stays visible to any signed-in user, FR-DATA-003.)
    can_view_payroll = has_permission(session, user.role, "payroll.view")
    return {
        "active_employees": active_employee_count(session),
        "employee_limit": EMPLOYEE_LIMIT,
        "present_today": present,
        "on_leave_today": on_leave,
        "pending_leave": pending,
        "latest_payroll": (
            {
                "month": latest.month,
                "status": latest.status,
                "currency": latest.currency,
                "net_minor": (
                    sum(line.net_minor for line in latest.lines)
                    + sum(a.amount_minor for a in latest.adjustments)
                    if can_view_payroll
                    else None
                ),
            }
            if latest
            else None
        ),
        "setup_complete": company is not None,
        # Prompted-backup signal for the frontend (FR-DATA-003).
        **backup_status(session),
    }
