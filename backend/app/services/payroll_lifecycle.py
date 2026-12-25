"""Payroll run lifecycle helpers: lookup, draft claim, snapshots.

Split out of the former ``payroll_run_routes`` module without
behaviour change. The atomic draft-mutation claim (one conditional
UPDATE on status+version) and the payslip snapshot freeze are
preserved exactly; finalize's atomic claim stays in
``payroll_finalize_routes`` with its idempotency handling.
"""

from typing import cast

from sqlalchemy import CursorResult, update
from sqlalchemy.orm import Session

from app.core.errors import conflict, not_found
from app.core.fsperms import ensure_private_dir, write_private_bytes
from app.core.paths import data_dir, files_dir
from app.db.models import Employee, PayrollLine, PayrollRun
from app.services.company import require_company

MAX_ONE_TIME_PER_LINE = 100
MAX_ADJUSTMENTS_PER_LINE = 100


def get_run(session: Session, run_id: int) -> PayrollRun:
    run = session.get(PayrollRun, run_id)
    if run is None:
        raise not_found("Payroll run")
    return run


def require_draft(run: PayrollRun) -> None:
    if run.status == "finalized":
        raise conflict(
            "Payroll run is finalized and read-only; record an adjustment instead",
            "payroll_finalized",
        )


def claim_draft_mutation(session: Session, run: PayrollRun) -> None:
    """Optimistically claim a draft mutation (item 5).

    One atomic conditional UPDATE bumps ``version`` only if the run
    is still a draft at the version this request read. A concurrent
    finalize/recompute/one-time change makes the claim fail with 409
    instead of interleaving writes into a finalized run.
    """
    expected = run.version or 0
    statement = (
        update(PayrollRun)
        .where(
            PayrollRun.id == run.id,
            PayrollRun.status == "draft",
            PayrollRun.version == expected,
        )
        .values(version=expected + 1)
    )
    result = cast(
        CursorResult[object],
        session.execute(statement, execution_options={"synchronize_session": False}),
    )
    if result.rowcount != 1:
        session.rollback()
        raise conflict(
            "Payroll run changed concurrently (or was finalized); "
            "refresh and try again",
            "payroll_conflict",
        )
    session.expire(run, ["version", "status"])


def get_line(run: PayrollRun, line_id: int) -> PayrollLine:
    for line in run.lines:
        if line.id == line_id:
            return line
    raise not_found("Payroll line")


def blocking_warnings(run: PayrollRun) -> list[str]:
    blocking = [
        warning
        for warning in run.warnings
        if warning.startswith("Missing salary structure")
        or warning.startswith("Net pay is negative")
    ]
    # Re-derive negative net from the lines themselves so a one-time
    # deduction added after the last recompute cannot slip through.
    known = set(blocking)
    for line in run.lines:
        if line.net_minor < 0:
            warning = f"Net pay is negative for {line.employee_name} ({line.code})."
            if warning not in known:
                blocking.append(warning)
    return blocking


def snapshot_for_payslips(session: Session, run: PayrollRun) -> None:
    """Freeze company + employee payslip fields at finalization."""
    company = require_company(session)
    run.company_name_snapshot = company.name
    run.company_contact_snapshot = " | ".join(
        part for part in (company.address, company.phone, company.email) if part
    )
    run.company_logo_snapshot_path = None
    if company.logo_path:
        source = (data_dir() / company.logo_path).resolve()
        if source.is_relative_to(files_dir().resolve()) and source.is_file():
            # Copy, so replacing the company logo later cannot change
            # an already-finalized payslip.
            suffix = source.suffix or ".png"
            relative = f"files/payroll-logos/run-{run.id}{suffix}"
            target = data_dir() / relative
            try:
                ensure_private_dir(target.parent)
                write_private_bytes(target, source.read_bytes())
                run.company_logo_snapshot_path = relative
            except OSError:
                run.company_logo_snapshot_path = None
    for line in run.lines:
        employee = session.get(Employee, line.employee_id)
        if employee is not None:
            line.department_snapshot = employee.department
            line.designation_snapshot = employee.designation
            line.bank_details_snapshot = employee.bank_details
            line.joining_date_snapshot = employee.joining_date
