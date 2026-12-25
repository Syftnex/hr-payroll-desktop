"""CSV/PDF reports (employee/attendance/leave/payroll registers).

Split out of the former payroll_routes god module; routes, order and
behaviour are unchanged (payroll_routes aggregates the routers).
"""

import csv
import io
from collections.abc import Sequence
from datetime import datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import (
    APIRouter,
    Depends,
    Response,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (
    DomainError,
    SessionDep,
    can_view_sensitive_employee_fields,
    employee_dict,
    ensure_permission,
    get_current_user,
    month_bounds,
    not_found,
    require_company,
    require_permission,
)
from app.api.people_routes import EMPLOYEE_FIELDS, csv_safe_cell
from app.db.models import (
    Attendance,
    Employee,
    LeaveCategory,
    LeaveRequest,
    PayrollRun,
    User,
)
from app.services.audit import record_audit
from app.services.pdf import make_report_pdf

router = APIRouter(
    prefix="/api", tags=["payroll"], dependencies=[Depends(get_current_user)]
)



REPORTS = {
    "employee-register",
    "attendance-summary",
    "leave-summary",
    "payroll-register",
}


_REPORT_STATUSES: dict[str, set[str]] = {
    "employee-register": {"active", "archived"},
    "attendance-summary": set(),
    "leave-summary": {"pending", "approved", "rejected"},
    "payroll-register": {"draft", "finalized"},
}


# reports.view alone is not enough: each report also needs the
# capability for the data it contains, and CNIC/bank columns in the
# employee register need employees.salary_view (field-level authz).
REPORT_PERMISSIONS = {
    "employee-register": "employees.view",
    "attendance-summary": "attendance.view",
    "leave-summary": "leave.view",
    "payroll-register": "payroll.view",
}


def _report_data(
    session: Session,
    name: str,
    month: str | None,
    employee_id: int | None,
    status: str | None,
    *,
    user: User | None = None,
    include_sensitive: bool = False,
) -> tuple[list[str], list[list[object]]]:
    if user is not None:
        ensure_permission(session, user, REPORT_PERMISSIONS[name])
        include_sensitive = can_view_sensitive_employee_fields(session, user)
    # Invalid filters are rejected, never silently ignored or treated
    # as "match nothing".
    if status and status not in _REPORT_STATUSES[name]:
        raise DomainError(
            422, "invalid_status", f"status is not valid for the {name} report"
        )
    if month:
        month_bounds(month)
    if name == "employee-register":
        stmt = select(Employee).order_by(Employee.code)
        if status in ("active", "archived"):
            stmt = stmt.where(Employee.status == status)
        if employee_id:
            stmt = stmt.where(Employee.id == employee_id)
        rows = [
            [
                employee_dict(e, include_sensitive=include_sensitive)[f] or ""
                for f in EMPLOYEE_FIELDS
            ]
            for e in session.scalars(stmt).all()
        ]
        return EMPLOYEE_FIELDS, rows
    if name == "attendance-summary":
        if not month:
            raise DomainError(422, "month_required", "month=YYYY-MM is required")
        start, end = month_bounds(month)
        counts: dict[int, dict[str, int]] = {}
        for row in session.scalars(
            select(Attendance).where(Attendance.date >= start, Attendance.date < end)
        ).all():
            bucket = counts.setdefault(
                row.employee_id,
                {"present": 0, "absent": 0, "half_day": 0, "leave": 0, "holiday": 0},
            )
            bucket[row.status] += 1
        rows = []
        for emp in session.scalars(select(Employee).order_by(Employee.name)).all():
            if employee_id and emp.id != employee_id:
                continue
            emp_bucket: dict[str, int] | None = counts.get(emp.id)
            if emp_bucket is None and emp.status != "active":
                continue
            emp_bucket = emp_bucket or {
                "present": 0,
                "absent": 0,
                "half_day": 0,
                "leave": 0,
                "holiday": 0,
            }
            rows.append(
                [
                    emp.code,
                    emp.name,
                    month,
                    emp_bucket["present"],
                    emp_bucket["absent"],
                    emp_bucket["half_day"],
                    emp_bucket["leave"],
                    emp_bucket["holiday"],
                ]
            )
        return (
            [
                "code",
                "name",
                "month",
                "present",
                "absent",
                "half_day",
                "leave",
                "holiday",
            ],
            rows,
        )
    if name == "leave-summary":
        leave_stmt = select(LeaveRequest).order_by(LeaveRequest.start_date)
        if status:
            leave_stmt = leave_stmt.where(LeaveRequest.status == status)
        if employee_id:
            leave_stmt = leave_stmt.where(LeaveRequest.employee_id == employee_id)
        rows = []
        for req in session.scalars(leave_stmt).all():
            if month and req.start_date.strftime("%Y-%m") != month:
                continue
            leave_emp = session.get(Employee, req.employee_id)
            cat = session.get(LeaveCategory, req.category_id)
            rows.append(
                [
                    leave_emp.code if leave_emp else "",
                    leave_emp.name if leave_emp else "",
                    cat.name if cat else "",
                    req.start_date.isoformat(),
                    req.end_date.isoformat(),
                    req.days,
                    req.status,
                ]
            )
        return (
            ["code", "name", "category", "start_date", "end_date", "days", "status"],
            rows,
        )
    # payroll-register
    payroll_stmt = select(PayrollRun).order_by(PayrollRun.month)
    if month:
        payroll_stmt = payroll_stmt.where(PayrollRun.month == month)
    if status:
        payroll_stmt = payroll_stmt.where(PayrollRun.status == status)
    rows = []
    for run in session.scalars(payroll_stmt).all():
        for line in run.lines:
            if employee_id and line.employee_id != employee_id:
                continue
            adj_total = sum(
                a.amount_minor for a in run.adjustments if a.line_id == line.id
            )
            rows.append(
                [
                    run.month,
                    run.status,
                    line.code,
                    line.employee_name,
                    line.basic_minor,
                    line.gross_minor,
                    line.deductions_minor,
                    line.net_minor,
                    adj_total,
                    line.net_minor + adj_total,
                    line.unpaid_days,
                    line.paid_status,
                    line.paid_date.isoformat() if line.paid_date else "",
                    line.payment_reference or "",
                ]
            )
    return (
        [
            "month",
            "run_status",
            "code",
            "name",
            "basic_minor",
            "gross_minor",
            "deductions_minor",
            "net_minor",
            "adjustments_minor",
            "net_with_adjustments_minor",
            "unpaid_days",
            "paid_status",
            "paid_date",
            "payment_reference",
        ],
        rows,
    )


def _csv_bytes(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(headers)
    writer.writerows([[csv_safe_cell(cell) for cell in row] for row in rows])
    return buffer.getvalue().encode()


@router.get("/reports/{report_name}.csv")
def report_csv(
    report_name: str,
    user: Annotated[User, Depends(require_permission("reports.view"))],
    session: SessionDep,
    month: str | None = None,
    employee_id: int | None = None,
    status: str | None = None,
) -> Response:
    if report_name not in REPORTS:
        raise not_found("Report")
    headers, rows = _report_data(
        session, report_name, month, employee_id, status, user=user
    )
    record_audit(
        session,
        user,
        action="report.export",
        entity_type="report",
        entity_id=report_name,
        summary=f"Report '{report_name}' downloaded as CSV ({len(rows)} row(s))",
    )
    session.commit()
    return Response(
        content=_csv_bytes(headers, rows),
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename={report_name}.csv",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/reports/{report_name}.pdf")
def report_pdf(
    report_name: str,
    user: Annotated[User, Depends(require_permission("reports.view"))],
    session: SessionDep,
    month: str | None = None,
    employee_id: int | None = None,
    status: str | None = None,
) -> Response:
    if report_name not in REPORTS:
        raise not_found("Report")
    company = require_company(session)
    headers, rows = _report_data(
        session, report_name, month, employee_id, status, user=user
    )
    title = report_name.replace("-", " ").title()
    filters = [f"{len(rows)} record(s)"]
    if month:
        filters.append(f"Month: {month}")
    if status:
        filters.append(f"Status: {status}")
    generated = datetime.now(ZoneInfo(company.timezone)).strftime(
        "%d %b %Y, %I:%M %p"
    )
    filters.append(f"Generated {generated}")
    # PDF shows the readable subset; CSV keeps every column.
    pdf_columns = {
        "employee-register": [
            "code", "name", "phone", "email", "joining_date",
            "department", "designation", "status",
        ],
        "payroll-register": [
            "code", "name", "basic_minor", "gross_minor",
            "deductions_minor", "net_minor", "adjustments_minor",
            "net_with_adjustments_minor", "unpaid_days", "paid_status",
        ],
    }.get(report_name, headers)
    indexes = [headers.index(column) for column in pdf_columns]
    pdf_headers = [headers[index] for index in indexes]
    pdf_rows = [[row[index] for index in indexes] for row in rows]
    record_audit(
        session,
        user,
        action="report.export",
        entity_type="report",
        entity_id=report_name,
        summary=f"Report '{report_name}' downloaded as PDF ({len(rows)} row(s))",
    )
    session.commit()
    return Response(
        content=make_report_pdf(
            company_name=company.name,
            title=title,
            subtitle=" | ".join(filters),
            headers=pdf_headers,
            rows=pdf_rows,
            currency=company.currency,
        ),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename={report_name}.pdf",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
