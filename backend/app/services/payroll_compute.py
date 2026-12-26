"""Payroll line computation: employment windows, unpaid days, lines."""

import hashlib
import json
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.dates import month_bounds
from app.db.models import (
    Attendance,
    Employee,
    Holiday,
    LeaveCategory,
    LeaveRequest,
    PayrollLine,
    PayrollLineComponent,
    PayrollRun,
    SalaryStructure,
)
from app.services.company import require_company
from app.services.leave_days import leave_day_weights
from app.services.payroll_calc import (
    Component,
    as_component_kind,
    calculate,
    prorate_minor,
)


def employment_window(
    emp: Employee, start: date, end: date
) -> tuple[date, date] | None:
    """[first, last] employed dates inside [start, end), or None.

    Joining mid-month starts employment on the joining date;
    archiving ends it on the archived date (inclusive). An employee
    archived with no recorded date (created/imported archived, or
    archived before dates were tracked) is treated as not employed
    in the month. Currently-active employees with no joining date
    are employed for the whole month.
    """
    first = start
    if emp.joining_date is not None:
        if emp.joining_date >= end:
            return None
        first = max(first, emp.joining_date)
    last = end - timedelta(days=1)
    if emp.status == "archived":
        if emp.archived_date is None or emp.archived_date < start:
            return None
        last = min(last, emp.archived_date)
    if last < first:
        return None
    return first, last


def _leave_weights(
    session: Session,
    employee_id: int,
    start: date,
    end: date,
    *,
    paid: bool,
    mode: str,
    working_days: set[int],
    employed: tuple[date, date],
) -> dict[date, float]:
    """Approved paid/unpaid leave weight per date inside employment."""
    first, last = employed
    category_ids = session.scalars(
        select(LeaveCategory.id).where(LeaveCategory.is_paid.is_(paid))
    ).all()
    if not category_ids:
        return {}
    requests = session.scalars(
        select(LeaveRequest).where(
            LeaveRequest.employee_id == employee_id,
            LeaveRequest.status == "approved",
            LeaveRequest.category_id.in_(category_ids),
            LeaveRequest.start_date < end,
            LeaveRequest.end_date >= start,
        )
    ).all()
    if not requests:
        return {}
    holidays = {
        row.date
        for row in session.scalars(
            select(Holiday).where(
                Holiday.date >= min(r.start_date for r in requests),
                Holiday.date <= max(r.end_date for r in requests),
            )
        ).all()
    }
    weights: dict[date, float] = {}
    for req in requests:
        for day, weight in leave_day_weights(
            req.start_date, req.end_date, req.days, mode, working_days, holidays
        ).items():
            if first <= day <= last:
                weights[day] = max(weights.get(day, 0.0), weight)
    return weights


def unpaid_days(
    session: Session,
    employee_id: int,
    start: date,
    end: date,
    *,
    mode: str,
    working_days: set[int],
    employed: tuple[date, date],
) -> float:
    """Unpaid weight per date, de-duplicated by taking the max.

    Attendance absent = 1.0 and half_day = 0.5 on the recorded date;
    approved unpaid leave uses the shared day-count helper (company
    working/calendar setting, fractional days proportional), so it
    agrees with leave creation. Approved *paid* leave cancels the
    attendance deduction for the same date: an absent mark on a paid
    leave day must never deduct salary (the conflict itself is
    reported separately and blocks finalization until resolved).
    Only dates inside the employment window count.
    """
    first, last = employed
    weights: dict[date, float] = {}
    for row in session.scalars(
        select(Attendance).where(
            Attendance.employee_id == employee_id,
            Attendance.date >= first,
            Attendance.date <= last,
        )
    ).all():
        if row.status == "absent":
            weights[row.date] = max(weights.get(row.date, 0.0), 1.0)
        elif row.status == "half_day":
            weights[row.date] = max(weights.get(row.date, 0.0), 0.5)
    for day, weight in _leave_weights(
        session, employee_id, start, end, paid=False, mode=mode,
        working_days=working_days, employed=employed,
    ).items():
        weights[day] = max(weights.get(day, 0.0), weight)
    for day, weight in _leave_weights(
        session, employee_id, start, end, paid=True, mode=mode,
        working_days=working_days, employed=employed,
    ).items():
        if day in weights:
            weights[day] = max(0.0, weights[day] - weight)
    return round(sum(weights.values()), 6)


def paid_leave_conflicts(session: Session, run: PayrollRun) -> list[str]:
    """Absent/half-day marks that fall on approved paid leave.

    Such a conflict must be resolved (fix the attendance mark or the
    leave) before the run can be finalized; the draft itself already
    treats the day as paid leave and does not deduct for it.
    """
    start, end = month_bounds(run.month)
    company = require_company(session)
    conflicts: list[str] = []
    employees = session.scalars(
        select(Employee).order_by(Employee.name, Employee.id)
    ).all()
    for emp in employees:
        window = employment_window(emp, start, end)
        if window is None:
            continue
        paid = _leave_weights(
            session, emp.id, start, end, paid=True,
            mode=run.unpaid_leave_day_count,
            working_days=set(company.working_days), employed=window,
        )
        if not paid:
            continue
        for row in session.scalars(
            select(Attendance)
            .where(
                Attendance.employee_id == emp.id,
                Attendance.date >= window[0],
                Attendance.date <= window[1],
                Attendance.status.in_(["absent", "half_day"]),
            )
            .order_by(Attendance.date)
        ).all():
            if paid.get(row.date, 0.0) > 0:
                conflicts.append(
                    f"Attendance conflict for {emp.name} ({emp.code}) on "
                    f"{row.date.isoformat()}: marked {row.status} but "
                    "approved paid leave covers this day. Fix the "
                    "attendance mark or the leave, then recompute."
                )
    return conflicts


def inputs_fingerprint(session: Session, run: PayrollRun) -> str:
    """Hash of every input the draft lines are computed from.

    Stored on the run at create/recompute and re-checked at
    finalize: any attendance, leave, salary, employee or settings
    change in between makes the draft outdated and blocks
    finalization until it is recomputed.
    """
    start, end = month_bounds(run.month)
    company = require_company(session)
    employees = []
    for emp in session.scalars(
        select(Employee).order_by(Employee.id)
    ).all():
        structure = session.scalar(
            select(SalaryStructure).where(SalaryStructure.employee_id == emp.id)
        )
        employees.append([
            emp.id, emp.code, emp.name, emp.status,
            emp.joining_date.isoformat() if emp.joining_date else None,
            emp.archived_date.isoformat() if emp.archived_date else None,
            structure.basic_minor if structure else None,
            sorted(
                [c.name, c.kind, c.amount_minor]
                for c in (structure.components if structure else [])
            ),
        ])
    attendance = [
        [row.employee_id, row.date.isoformat(), row.status]
        for row in session.scalars(
            select(Attendance)
            .where(Attendance.date >= start, Attendance.date < end)
            .order_by(Attendance.employee_id, Attendance.date, Attendance.id)
        ).all()
    ]
    categories = {
        row.id: row.is_paid
        for row in session.scalars(select(LeaveCategory)).all()
    }
    leave = [
        [
            row.employee_id, row.category_id, categories.get(row.category_id),
            row.start_date.isoformat(), row.end_date.isoformat(),
            row.days, row.status,
        ]
        for row in session.scalars(
            select(LeaveRequest)
            .where(LeaveRequest.start_date < end, LeaveRequest.end_date >= start)
            .order_by(LeaveRequest.id)
        ).all()
    ]
    holidays = [
        row.date.isoformat()
        for row in session.scalars(
            select(Holiday)
            .where(Holiday.date >= start, Holiday.date < end)
            .order_by(Holiday.date)
        ).all()
    ]
    payload = {
        "month": run.month,
        "unpaid_divisor_days": run.unpaid_divisor_days,
        "unpaid_leave_day_count": run.unpaid_leave_day_count,
        "working_days": sorted(company.working_days),
        "employees": employees,
        "attendance": attendance,
        "leave": leave,
        "holidays": holidays,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode()
    ).hexdigest()


def draft_outdated(session: Session, run: PayrollRun) -> bool:
    return (
        run.status == "draft"
        and run.inputs_fingerprint != inputs_fingerprint(session, run)
    )


def compute_lines(
    session: Session,
    run: PayrollRun,
    preserved_one_time: dict[int, list[Component]] | None = None,
    preserved_payment: dict[int, tuple[str, date | None, str | None]] | None = None,
) -> list[str]:
    start, end = month_bounds(run.month)
    month_days = (end - start).days
    company = require_company(session)
    warnings: list[str] = []
    # Everyone employed at any point in the month enters payroll:
    # active employees, mid-month joiners, and employees archived
    # during/after the month (pro-rated by days employed).
    candidates = session.scalars(
        select(Employee).order_by(Employee.name, Employee.id)
    ).all()
    employed: list[tuple[Employee, tuple[date, date]]] = []
    for emp in candidates:
        window = employment_window(emp, start, end)
        if window is not None:
            employed.append((emp, window))
    if not employed:
        warnings.append("No employees were employed in this payroll month.")
    employed_ids = {emp.id for emp, _window in employed}
    warnings.extend(paid_leave_conflicts(session, run))
    pending = session.scalars(
        select(LeaveRequest).where(
            LeaveRequest.status == "pending",
            LeaveRequest.start_date < end,
            LeaveRequest.end_date >= start,
        )
    ).all()
    for req in pending:
        if req.employee_id not in employed_ids:
            continue
        pending_emp = session.get(Employee, req.employee_id)
        warnings.append(
            f"Unresolved pending leave for "
            f"{pending_emp.name if pending_emp else req.employee_id} "
            f"({req.start_date.isoformat()} to {req.end_date.isoformat()})."
        )
    for emp, window in employed:
        employed_days = (window[1] - window[0]).days + 1
        structure = session.scalar(
            select(SalaryStructure).where(SalaryStructure.employee_id == emp.id)
        )
        if structure is None:
            warnings.append(f"Missing salary structure for {emp.name} ({emp.code}).")
            basic = 0
            components: list[Component] = []
        else:
            # Basic and recurring components pro-rate by calendar
            # days employed in the month; one-time items do not.
            basic = prorate_minor(structure.basic_minor, employed_days, month_days)
            components = [
                Component(
                    c.name,
                    as_component_kind(c.kind),
                    prorate_minor(c.amount_minor, employed_days, month_days),
                )
                for c in structure.components
            ]
        one_time = (preserved_one_time or {}).get(emp.id, [])
        unpaid = unpaid_days(
            session,
            emp.id,
            start,
            end,
            mode=run.unpaid_leave_day_count,
            working_days=set(company.working_days),
            employed=window,
        )
        # The absence daily rate comes from the full monthly basic,
        # not the pro-rated basic: scale unpaid days by the inverse
        scaled_unpaid = (
            unpaid * month_days / employed_days
            if employed_days < month_days
            else unpaid
        )
        result = calculate(
            basic, components + one_time, scaled_unpaid, run.unpaid_divisor_days
        )
        if result.net_minor < 0:
            warnings.append(f"Net pay is negative for {emp.name} ({emp.code}).")
        paid_status, paid_date, reference = (preserved_payment or {}).get(
            emp.id, ("unpaid", None, None)
        )
        line = PayrollLine(
            employee_id=emp.id,
            employee_name=emp.name,
            code=emp.code,
            basic_minor=result.basic_minor,
            gross_minor=result.gross_minor,
            deductions_minor=result.deductions_minor,
            net_minor=result.net_minor,
            unpaid_days=unpaid,
            paid_status=paid_status,
            paid_date=paid_date,
            payment_reference=reference,
        )
        line.components = [
            PayrollLineComponent(
                name=c.name,
                kind=c.kind,
                amount_minor=c.amount_minor,
                is_one_time=c.is_one_time,
            )
            for c in result.components
        ]
        run.lines.append(line)
    return warnings
