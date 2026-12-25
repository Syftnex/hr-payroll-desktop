"""Optional demo seed. Never runs automatically.

Usage: python -m app.seed_demo --confirm
Creates setup (admin / demo-admin-password, plus operator /
demo-operator-password) only if setup is incomplete, and seeds fictional
demo data for screenshots: 18 employees (10 active, 8 archived) with
salary structures, current-month attendance, leave requests, holidays,
and previous-month (finalized, paid) + current-month (draft) payroll.
All dates are relative to today so screenshots always look current.
Refuses to add demo employees to an installation that already has
employees. All names are fictional; emails use example.test.
"""

import argparse
import calendar
import sys
from datetime import date, datetime, time, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db import models  # noqa: F401
from app.db.models import (
    Attendance,
    AttendanceAudit,
    AuditLog,
    Company,
    Employee,
    Holiday,
    LeaveCategory,
    LeaveRequest,
    Notification,
    PayrollLine,
    PayrollLineComponent,
    PayrollRun,
    SalaryComponent,
    SalaryStructure,
    User,
    utcnow,
)
from app.db.session import Base, SessionLocal, engine
from app.services.notifications import month_label, notify
from app.services.payroll_calc import Component, as_component_kind, calculate

# (name, department, designation, basic_minor, joining_days_ago)
# First 10 are active (the free limit), remaining 8 archived.
# Money is integer minor units (paisa): 15_000_000 = PKR 150,000.00.
DEMO_EMPLOYEES: list[tuple[str, str, str, int, int]] = [
    ("Sarah Khan", "Operations", "Operations Manager", 18_500_000, 1240),
    ("Tom Ali", "Operations", "Operations Officer", 9_500_000, 860),
    ("Priya Shah", "Finance", "Senior Accountant", 14_000_000, 1095),
    ("Bilal Ahmed", "Finance", "Accounts Officer", 8_500_000, 540),
    ("Ayesha Malik", "Human Resources", "HR Executive", 11_000_000, 730),
    ("Danish Iqbal", "Information Technology", "Software Engineer", 16_500_000, 640),
    ("Fatima Noor", "Information Technology", "Support Engineer", 10_500_000, 420),
    ("Hassan Raza", "Sales", "Sales Executive", 9_000_000, 365),
    ("Mahnoor Aslam", "Sales", "Sales Manager", 17_000_000, 980),
    ("Usman Tariq", "Warehouse", "Warehouse Supervisor", 8_000_000, 300),
    ("Zainab Hussain", "Operations", "Operations Officer", 8_800_000, 1500),
    ("Ali Hamza", "Finance", "Accounts Assistant", 6_500_000, 1400),
    ("Iqra Bibi", "Human Resources", "HR Assistant", 6_000_000, 1320),
    (
        "Shahid Mehmood",
        "Information Technology",
        "Systems Administrator",
        13_500_000,
        1600,
    ),
    ("Nadia Parveen", "Sales", "Sales Representative", 7_500_000, 1210),
    ("Kamran Sheikh", "Warehouse", "Store Keeper", 5_800_000, 1150),
    ("Rabia Anwar", "Customer Support", "Support Officer", 7_000_000, 1080),
    ("Faisal Nawaz", "Customer Support", "Support Manager", 12_500_000, 1700),
]
ACTIVE_COUNT = 10
TRANSPORT_MINOR = 500_000  # PKR 5,000.00 earning for everyone


def _is_working_day(day: date) -> bool:
    return day.weekday() < 5  # Monday-Friday


def _working_days(start: date, end: date) -> list[date]:
    days = []
    day = start
    while day <= end:
        if _is_working_day(day):
            days.append(day)
        day += timedelta(days=1)
    return days


def _month_bounds(any_day: date) -> tuple[date, date]:
    last = calendar.monthrange(any_day.year, any_day.month)[1]
    return date(any_day.year, any_day.month, 1), date(any_day.year, any_day.month, last)


def _previous_month(any_day: date) -> tuple[date, date]:
    return _month_bounds(any_day.replace(day=1) - timedelta(days=1))


def _shift_to_working_day(day: date) -> date:
    while not _is_working_day(day):
        day += timedelta(days=1)
    return day


def _leave_days(start: date, end: date, holidays: set[date]) -> float:
    """Working days in range excluding holidays (mirrors the API default)."""
    return float(sum(1 for day in _working_days(start, end) if day not in holidays))


def _ensure_setup(session: Session) -> dict[str, LeaveCategory]:
    if session.scalar(select(Company.id)) is None:
        company = Company(
            name="Northwind Traders",
            currency="PKR",
            timezone="Asia/Karachi",
            email="hr@northwind.test",
            phone="+92-300-0000000",
            address="14 Canal Road, Lahore",
        )
        company.working_days = [1, 2, 3, 4, 5]  # Mon-Fri (0=Sunday)
        session.add(company)
    for username, display_name, password, role in [
        ("admin", "Imran Sheikh", "demo-admin-password", "admin"),
        ("operator", "Ayesha Malik", "demo-operator-password", "operator"),
    ]:
        if session.scalar(select(User.id).where(User.username == username)) is None:
            session.add(
                User(
                    username=username,
                    display_name=display_name,
                    password_hash=hash_password(password),
                    role=role,
                )
            )
    categories: dict[str, LeaveCategory] = {}
    for name, is_paid in [
        ("Annual", True),
        ("Casual", True),
        ("Sick", True),
        ("Unpaid", False),
    ]:
        category = session.scalar(
            select(LeaveCategory).where(LeaveCategory.name == name)
        )
        if category is None:
            category = LeaveCategory(name=name, is_paid=is_paid)
            session.add(category)
        categories[name] = category
    session.flush()
    return categories


def _seed_employees(session: Session, today: date) -> list[Employee]:
    employees: list[Employee] = []
    for index, (name, dept, designation, basic, joined_ago) in enumerate(
        DEMO_EMPLOYEES, start=1
    ):
        slug = name.lower().replace(" ", ".")
        employee = Employee(
            code=f"EMP-{index:03d}",
            name=name,
            department=dept,
            designation=designation,
            joining_date=today - timedelta(days=joined_ago),
            status="active" if index <= ACTIVE_COUNT else "archived",
            email=f"{slug}@example.test",
            phone=f"+92-300-00001{index:02d}",
            address=f"{index + 20} Canal Road, Lahore",
            emergency_contact=f"Family contact (+92-300-00002{index:02d})",
            bank_details=f"City Bank, account ending {index:04d}",
        )
        session.add(employee)
        session.flush()
        structure = SalaryStructure(employee_id=employee.id, basic_minor=basic)
        structure.components = [
            SalaryComponent(
                name="Transport allowance",
                kind="earning",
                amount_minor=TRANSPORT_MINOR,
            ),
            SalaryComponent(
                name="Provident fund",
                kind="deduction",
                amount_minor=basic * 5 // 100,  # 5% of basic, minor units
            ),
        ]
        session.add(structure)
        employees.append(employee)
    session.flush()
    return employees


def _seed_holidays(session: Session, today: date) -> set[date]:
    prev_start, prev_end = _previous_month(today)
    prev_working = _working_days(prev_start, prev_end)
    planned = [
        (prev_working[len(prev_working) // 2], "Founders Day"),
        (_shift_to_working_day(today + timedelta(days=12)), "Public Holiday"),
        (_shift_to_working_day(today + timedelta(days=40)), "Company Holiday"),
    ]
    dates: set[date] = set()
    for day, name in planned:
        if session.scalar(select(Holiday.id).where(Holiday.date == day)) is None:
            session.add(Holiday(date=day, name=name))
        dates.add(day)
    session.flush()
    return dates


def _seed_leave(
    session: Session,
    today: date,
    active: list[Employee],
    categories: dict[str, LeaveCategory],
    holidays: set[date],
) -> list[LeaveRequest]:
    month_start, month_end = _month_bounds(today)
    prev_start, prev_end = _previous_month(today)
    prev_working = _working_days(prev_start, prev_end)

    # Unpaid leave inside the current payroll month: two adjacent working
    # days, preferably already past so attendance shows them as leave.
    month_working = _working_days(month_start, month_end)
    adjacent = [
        (first, second)
        for first, second in zip(month_working, month_working[1:], strict=False)
        if second - first == timedelta(days=1)
    ]
    past_pairs = [pair for pair in adjacent if pair[1] < today]
    unpaid_start, unpaid_end = past_pairs[-1] if past_pairs else adjacent[0]

    def request(
        employee: Employee,
        category: str,
        start: date,
        end: date,
        status: str,
        notes: str,
    ) -> LeaveRequest:
        req = LeaveRequest(
            employee_id=employee.id,
            category_id=categories[category].id,
            start_date=start,
            end_date=end,
            days=_leave_days(start, end, holidays),
            status=status,
            notes=notes,
        )
        session.add(req)
        return req

    requests = [
        # Approved, covering today.
        request(
            active[0],
            "Annual",
            today - timedelta(days=1),
            today + timedelta(days=2),
            "approved",
            "Family trip.",
        ),
        # Approved unpaid leave in the current payroll month.
        request(
            active[2],
            "Unpaid",
            unpaid_start,
            unpaid_end,
            "approved",
            "Personal work.",
        ),
        # Approved leave in the previous month.
        request(
            active[6],
            "Casual",
            prev_working[4],
            prev_working[6],
            "approved",
            "Family commitment.",
        ),
        # Pending requests awaiting a decision.
        request(
            active[3],
            "Annual",
            _shift_to_working_day(today + timedelta(days=7)),
            _shift_to_working_day(today + timedelta(days=7)) + timedelta(days=4),
            "pending",
            "Family commitment.",
        ),
        request(
            active[4],
            "Sick",
            _shift_to_working_day(today + timedelta(days=3)),
            _shift_to_working_day(today + timedelta(days=3)) + timedelta(days=1),
            "pending",
            "Family commitment.",
        ),
        request(
            active[7],
            "Casual",
            _shift_to_working_day(today + timedelta(days=16)),
            _shift_to_working_day(today + timedelta(days=16)) + timedelta(days=2),
            "pending",
            "Family commitment.",
        ),
        # Rejected request.
        request(
            active[8],
            "Annual",
            _shift_to_working_day(today + timedelta(days=21)),
            _shift_to_working_day(today + timedelta(days=21)) + timedelta(days=6),
            "rejected",
            "Personal work.",
        ),
    ]
    session.flush()
    return requests


def _seed_attendance(
    session: Session,
    today: date,
    active: list[Employee],
    leave_requests: list[LeaveRequest],
) -> dict[int, dict[date, str]]:
    month_start, _ = _month_bounds(today)
    days = _working_days(month_start, today)
    if today not in days:  # weekend: still mark today for the dashboard
        days.append(today)
    # Approved leave days in the current month show as leave attendance.
    leave_days: dict[int, set[date]] = {}
    for req in leave_requests:
        if req.status != "approved":
            continue
        day = max(req.start_date, month_start)
        while day <= min(req.end_date, today):
            leave_days.setdefault(req.employee_id, set()).add(day)
            day += timedelta(days=1)

    attendance: dict[int, dict[date, str]] = {}
    for index, employee in enumerate(active):
        rows: dict[date, str] = {}
        for day in days:
            if day in leave_days.get(employee.id, set()):
                status = "leave"
            elif day == today:
                # Varied dashboard today: 1 leave (above), 1 absent,
                # 1 half day, everyone else present.
                status = {3: "absent", 4: "half_day"}.get(index, "present")
            elif (index * 11 + day.toordinal()) % 29 == 0:
                status = "absent"
            elif (index * 7 + day.toordinal()) % 31 == 0:
                status = "half_day"
            else:
                status = "present"
            rows[day] = status
            session.add(Attendance(employee_id=employee.id, date=day, status=status))
        attendance[employee.id] = rows
    session.flush()
    return attendance


def _unpaid_days(
    employee_id: int,
    start: date,
    end: date,
    attendance: dict[int, dict[date, str]],
    leave_requests: list[LeaveRequest],
    unpaid_category_id: int,
) -> float:
    """Mirror the payroll API: absent/unpaid-leave 1.0, half_day 0.5, deduped."""
    full: set[date] = set()
    half: set[date] = set()
    for day, status in attendance.get(employee_id, {}).items():
        if not start <= day < end:
            continue
        if status == "absent":
            full.add(day)
        elif status == "half_day":
            half.add(day)
    for req in leave_requests:
        if (
            req.employee_id != employee_id
            or req.status != "approved"
            or req.category_id != unpaid_category_id
        ):
            continue
        day = max(req.start_date, start)
        last = min(req.end_date, end - timedelta(days=1))
        while day <= last:
            full.add(day)
            day += timedelta(days=1)
    return float(len(full)) + 0.5 * len(half - full)


def _seed_payroll(
    session: Session,
    today: date,
    active: list[Employee],
    structures: dict[int, SalaryStructure],
    attendance: dict[int, dict[date, str]],
    leave_requests: list[LeaveRequest],
    unpaid_category_id: int,
) -> None:
    month_start, month_end = _month_bounds(today)
    prev_start, prev_end = _previous_month(today)
    runs = [
        # (month start, month end, status, finalized_at, paid_date)
        (
            prev_start,
            prev_end,
            "finalized",
            datetime.combine(prev_end, time(17, 0)),
            prev_end,
        ),
        (month_start, month_end, "draft", None, None),
    ]
    for start, end, status, finalized_at, paid_date in runs:
        month = start.strftime("%Y-%m")
        if session.scalar(select(PayrollRun.id).where(PayrollRun.month == month)):
            continue
        run = PayrollRun(
            month=month,
            status=status,
            currency="PKR",
            unpaid_divisor_days=30,
            finalized_at=finalized_at,
        )
        warnings: list[str] = []
        if status == "draft":
            for req in leave_requests:
                if (
                    req.status == "pending"
                    and req.start_date <= end
                    and (req.end_date >= start)
                ):
                    employee = next(e for e in active if e.id == req.employee_id)
                    warnings.append(
                        f"Unresolved pending leave for {employee.name} "
                        f"({req.start_date.isoformat()} to "
                        f"{req.end_date.isoformat()})."
                    )
        run.warnings = warnings
        for employee in active:
            structure = structures[employee.id]
            components = [
                Component(c.name, as_component_kind(c.kind), c.amount_minor)
                for c in structure.components
            ]
            unpaid = _unpaid_days(
                employee.id,
                start,
                end + timedelta(days=1),
                attendance,
                leave_requests,
                unpaid_category_id,
            )
            result = calculate(
                structure.basic_minor, components, unpaid, run.unpaid_divisor_days
            )
            line = PayrollLine(
                employee_id=employee.id,
                employee_name=employee.name,
                code=employee.code,
                basic_minor=result.basic_minor,
                gross_minor=result.gross_minor,
                deductions_minor=result.deductions_minor,
                net_minor=result.net_minor,
                unpaid_days=result.unpaid_days,
                paid_status="paid" if paid_date else "unpaid",
                paid_date=paid_date,
                payment_reference=(
                    f"DEMO-PAY-{month}-{employee.code}" if paid_date else None
                ),
            )
            line.components = [
                PayrollLineComponent(
                    name=c.name, kind=c.kind, amount_minor=c.amount_minor
                )
                for c in result.components
            ]
            run.lines.append(line)
        session.add(run)
    session.flush()


def _seed_notifications(
    session: Session,
    today: date,
    active: list[Employee],
    leave_requests: list[LeaveRequest],
) -> None:
    """Demo notifications matching the seeded records (the seed writes
    rows directly, bypassing the API events that normally notify).
    Backup-due is not seeded: it is raised lazily on first listing
    because no backup exists yet. Older events are marked read so the
    menu shows a realistic read/unread mix."""
    runs = {run.month: run for run in session.scalars(select(PayrollRun)).all()}
    prev_start, _prev_end = _previous_month(today)
    month_start, _month_end = _month_bounds(today)
    prev_run = runs.get(prev_start.strftime("%Y-%m"))
    draft_run = runs.get(month_start.strftime("%Y-%m"))

    notify(
        session,
        kind="employee_limit_reached",
        title="Employee limit reached",
        body=(
            "The free HR Payroll limit of 10 active employees is "
            "reached. Archive an employee or upgrade to add more; "
            "existing records stay fully accessible."
        ),
        view="employees",
        entity_type="employee",
    )
    approved = next((r for r in leave_requests if r.status == "approved"), None)
    if approved is not None:
        employee = next(e for e in active if e.id == approved.employee_id)
        notify(
            session,
            kind="leave_approved",
            title="Leave request approved",
            body=(
                f"{employee.name}'s leave from "
                f"{approved.start_date.isoformat()} to "
                f"{approved.end_date.isoformat()} was approved."
            ),
            view="leave",
            entity_type="leave_request",
            entity_id=approved.id,
            dedupe_key=f"leave:{approved.id}:approved",
        )
    if prev_run is not None:
        notify(
            session,
            kind="payroll_finalized",
            title="Payroll finalized",
            body=(
                f"Payroll for {month_label(prev_run.month)} is finalized "
                f"for {len(prev_run.lines)} employee(s). Payslips can now "
                "be downloaded."
            ),
            view="payroll",
            entity_type="payroll_run",
            entity_id=prev_run.id,
            dedupe_key=f"payroll:{prev_run.id}:finalized",
        )
        notify(
            session,
            kind="payroll_paid",
            title="Payroll paid",
            body=(
                f"Every line of the {month_label(prev_run.month)} payroll "
                f"is marked paid ({len(prev_run.lines)} employee(s))."
            ),
            view="payroll",
            entity_type="payroll_run",
            entity_id=prev_run.id,
        )
    # One attendance correction with its audit row, as the API records it.
    corrected_day = _shift_to_working_day(today - timedelta(days=2))
    session.add(
        AttendanceAudit(
            employee_id=active[1].id,
            date=corrected_day,
            old_status="absent",
            new_status="present",
            reason="Correction: was present, marked absent by mistake.",
            actor="admin",
        )
    )
    notify(
        session,
        kind="attendance_correction",
        title="Attendance corrected",
        body=(
            f"1 correction(s) for {corrected_day.isoformat()} by admin: "
            f"{active[1].name}: absent -> present (attendance correction)."
        ),
        view="attendance",
        entity_type="attendance",
    )
    pending = [r for r in leave_requests if r.status == "pending"]
    for req in pending:
        employee = next(e for e in active if e.id == req.employee_id)
        notify(
            session,
            kind="leave_pending",
            title="Leave request pending",
            body=(
                f"{employee.name} requested leave from "
                f"{req.start_date.isoformat()} to {req.end_date.isoformat()} "
                f"({req.days:g} day(s)). Approve or reject it in Leave."
            ),
            view="leave",
            entity_type="leave_request",
            entity_id=req.id,
            dedupe_key=f"leave:{req.id}:pending",
        )
    if draft_run is not None:
        notify(
            session,
            kind="payroll_draft_ready",
            title="Payroll draft ready",
            body=(
                f"Draft payroll for {month_label(draft_run.month)} is ready "
                f"to review: {len(draft_run.lines)} employee(s)"
                + (
                    f", {len(draft_run.warnings)} warning(s) to check."
                    if draft_run.warnings
                    else ", no warnings."
                )
            ),
            view="payroll",
            entity_type="payroll_run",
            entity_id=draft_run.id,
            dedupe_key=f"payroll:{draft_run.id}:draft",
        )
    session.flush()
    # Older, already-seen events read; actionable ones stay unread.
    session.execute(
        update(Notification)
        .where(
            Notification.kind.in_(
                ["leave_approved", "payroll_finalized", "payroll_paid"]
            )
        )
        .values(read_at=utcnow())
    )


def _seed_audit_log(
    session: Session,
    today: date,
    active: list[Employee],
    leave_requests: list[LeaveRequest],
) -> None:
    """Demo audit entries matching the seeded records (the seed writes
    rows directly, bypassing the API actions that normally audit).
    Timestamps are spread over recent days, stored as naive UTC."""
    admin = session.scalar(select(User).where(User.username == "admin"))
    operator = session.scalar(select(User).where(User.username == "operator"))
    runs = {run.month: run for run in session.scalars(select(PayrollRun)).all()}
    prev_start, prev_end = _previous_month(today)
    month_start, _month_end = _month_bounds(today)
    prev_run = runs.get(prev_start.strftime("%Y-%m"))
    draft_run = runs.get(month_start.strftime("%Y-%m"))
    approved = next((r for r in leave_requests if r.status == "approved"), None)
    approved_employee = (
        next((e for e in active if e.id == approved.employee_id), None)
        if approved is not None
        else None
    )

    def at(days_ago: int, hour: int, minute: int = 0) -> datetime:
        day = today - timedelta(days=days_ago)
        return datetime.combine(day, time(hour, minute))

    # (actor, action, entity_type, entity_id, summary, created_at)
    entries: list[tuple[User | None, str, str, object, str, datetime]] = [
        (
            admin,
            "auth.login",
            "session",
            admin.id if admin else None,
            "admin signed in",
            at(0, 4, 12),
        ),
        (
            operator,
            "auth.login",
            "session",
            operator.id if operator else None,
            "operator signed in",
            at(0, 4, 20),
        ),
        (
            operator,
            "employee.update",
            "employee",
            active[1].id,
            f"Employee {active[1].name} ({active[1].code}) updated",
            at(0, 5, 2),
        ),
        (
            operator,
            "attendance.correction",
            "attendance",
            _shift_to_working_day(today - timedelta(days=2)).isoformat(),
            (
                f"1 attendance correction(s) for "
                f"{_shift_to_working_day(today - timedelta(days=2)).isoformat()}: "
                f"{active[1].name}: absent -> present "
                "(Correction: was present, marked absent by mistake.)"
            ),
            at(1, 6, 40),
        ),
        (
            admin,
            "settings.company_update",
            "company",
            1,
            "Company settings updated (phone) for 'Northwind Traders'",
            at(2, 7, 15),
        ),
        (
            admin,
            "user.create",
            "user",
            operator.id if operator else None,
            "User operator (Ayesha Malik) created with role operator",
            at(6, 5, 30),
        ),
        (
            admin,
            "employee.import",
            "employee",
            None,
            "Employee CSV import finished: 18 imported, 0 row(s) rejected",
            at(6, 5, 45),
        ),
    ]
    if approved is not None and approved_employee is not None:
        entries.append(
            (
                admin,
                "leave.approve",
                "leave_request",
                approved.id,
                (
                    f"Leave request approved for {approved_employee.name}: "
                    f"Annual {approved.start_date.isoformat()} to "
                    f"{approved.end_date.isoformat()}"
                ),
                at(3, 8, 5),
            )
        )
    if prev_run is not None:
        entries.extend(
            [
                (
                    operator,
                    "payroll.create",
                    "payroll_run",
                    prev_run.id,
                    (
                        f"Draft payroll created for {prev_run.month} "
                        f"({len(prev_run.lines)} employee(s), 0 warning(s))"
                    ),
                    datetime.combine(prev_end - timedelta(days=2), time(6, 0)),
                ),
                (
                    admin,
                    "payroll.finalize",
                    "payroll_run",
                    prev_run.id,
                    (
                        f"Payroll for {prev_run.month} finalized "
                        f"({len(prev_run.lines)} employee(s))"
                    ),
                    datetime.combine(prev_end - timedelta(days=1), time(11, 30)),
                ),
                (
                    admin,
                    "payroll.payment",
                    "payroll_run",
                    prev_run.id,
                    (
                        f"{active[0].name}'s {prev_run.month} payroll "
                        f"marked paid on {prev_end.isoformat()}"
                    ),
                    datetime.combine(prev_end, time(12, 0)),
                ),
                (
                    admin,
                    "backup.create",
                    "backup",
                    "syftnex-backup.zip",
                    "Full backup created (syftnex-backup.zip)",
                    datetime.combine(prev_end, time(12, 20)),
                ),
            ]
        )
    if draft_run is not None:
        entries.append(
            (
                operator,
                "payroll.create",
                "payroll_run",
                draft_run.id,
                (
                    f"Draft payroll created for {draft_run.month} "
                    f"({len(draft_run.lines)} employee(s), "
                    f"{len(draft_run.warnings)} warning(s))"
                ),
                at(1, 9, 10),
            )
        )
    for actor, action, entity_type, entity_id, summary, created_at in entries:
        session.add(
            AuditLog(
                actor_id=actor.id if actor else None,
                actor_username=actor.username if actor else "admin",
                actor_role=actor.role if actor else "admin",
                action=action,
                entity_type=entity_type,
                entity_id=None if entity_id is None else str(entity_id),
                summary=summary,
                created_at=created_at,
            )
        )
    session.flush()


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed fictional demo data")
    parser.add_argument(
        "--confirm", action="store_true", help="required to write demo data"
    )
    args = parser.parse_args()
    if not args.confirm:
        print("Refusing: pass --confirm to seed demo data.", file=sys.stderr)
        return 2
    Base.metadata.create_all(engine)
    session = SessionLocal()
    try:
        # Never plant known demo credentials into a real install: refuse
        # when any company, user, or employee already exists.
        if (
            session.scalar(select(Company.id)) is not None
            or session.scalar(select(User.id)) is not None
            or session.scalar(select(Employee.id)) is not None
        ):
            print(
                "Refusing: this database already has a company, users, "
                "or employees. Demo seed only runs on an empty database.",
                file=sys.stderr,
            )
            return 1
        today = date.today()
        categories = _ensure_setup(session)
        employees = _seed_employees(session, today)
        active = employees[:ACTIVE_COUNT]
        structures = {
            structure.employee_id: structure
            for structure in session.scalars(select(SalaryStructure)).all()
        }
        holidays = _seed_holidays(session, today)
        leave_requests = _seed_leave(session, today, active, categories, holidays)
        attendance = _seed_attendance(session, today, active, leave_requests)
        _seed_payroll(
            session,
            today,
            active,
            structures,
            attendance,
            leave_requests,
            categories["Unpaid"].id,
        )
        _seed_notifications(session, today, active, leave_requests)
        _seed_audit_log(session, today, active, leave_requests)
        session.commit()
        print(
            "Demo data seeded: 18 employees (10 active, 8 archived), "
            "attendance, leave, payroll, notifications and audit log. Logins: "
            "admin / demo-admin-password, "
            "operator / demo-operator-password."
        )
        return 0
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
