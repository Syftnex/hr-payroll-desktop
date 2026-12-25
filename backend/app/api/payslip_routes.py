"""Payslip PDF for one payroll line.

Split out of the former payroll_routes god module; routes, order and
behaviour are unchanged (payroll_routes aggregates the routers).
"""

from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    Response,
)

from app.api.deps import (
    SessionDep,
    conflict,
    get_current_user,
    require_company,
    require_permission,
)
from app.core.paths import data_dir, files_dir
from app.db.models import (
    Employee,
    User,
)
from app.services.audit import record_audit
from app.services.notifications import (
    month_label,
)
from app.services.payroll_lifecycle import get_line, get_run
from app.services.pdf import PayslipData, make_payslip_pdf, prepare_logo_image

router = APIRouter(
    prefix="/api", tags=["payroll"], dependencies=[Depends(get_current_user)]
)


def _money(minor: int, currency: str) -> str:
    sign = "-" if minor < 0 else ""
    value = abs(minor)
    return f"{currency} {sign}{value // 100:,}.{value % 100:02d}"


@router.get("/payroll/{run_id}/lines/{line_id}/payslip.pdf")
def payslip_pdf(
    run_id: int,
    line_id: int,
    user: Annotated[User, Depends(require_permission("payroll.payslip"))],
    session: SessionDep,
) -> Response:
    run = get_run(session, run_id)
    if run.status != "finalized":
        raise conflict(
            "Payslips are generated from a finalized payroll run; "
            "finalize this run first",
            "payroll_not_finalized",
        )
    line = get_line(run, line_id)
    company = require_company(session)
    currency = run.currency or company.currency
    contact = " | ".join(
        part for part in (company.address, company.phone, company.email) if part
    )
    employee = session.get(Employee, line.employee_id)
    earnings: list[tuple[str, str]] = [
        ("Basic salary", _money(line.basic_minor, currency))
    ]
    deductions: list[tuple[str, str]] = []
    for comp in line.components:
        target = earnings if comp.kind == "earning" else deductions
        target.append((comp.name, _money(comp.amount_minor, currency)))
    adjustments = [a for a in run.adjustments if a.line_id == line.id]
    for adj in adjustments:
        target = earnings if adj.amount_minor >= 0 else deductions
        target.append((adj.description, _money(abs(adj.amount_minor), currency)))
    net = line.net_minor + sum(a.amount_minor for a in adjustments)
    # Finalized snapshots win over current company/employee values;
    # runs finalized before snapshots existed fall back to current.
    has_snapshot = run.company_name_snapshot is not None
    logo_path = run.company_logo_snapshot_path if has_snapshot else company.logo_path
    logo_image = None
    if logo_path:
        logo_file = (data_dir() / logo_path).resolve()
        if logo_file.is_relative_to(files_dir().resolve()) and logo_file.is_file():
            logo_image = prepare_logo_image(logo_file.read_bytes())
    pdf = make_payslip_pdf(
        PayslipData(
            company_name=run.company_name_snapshot or company.name,
            company_contact=(
                run.company_contact_snapshot
                if run.company_contact_snapshot is not None
                else contact
            ),
            period_label=month_label(run.month),
            employee_name=line.employee_name,
            employee_code=line.code,
            department=(
                line.department_snapshot
                if line.department_snapshot is not None
                else (employee.department or "" if employee else "")
            ),
            designation=(
                line.designation_snapshot
                if line.designation_snapshot is not None
                else (employee.designation or "" if employee else "")
            ),
            joining_date=(
                line.joining_date_snapshot.isoformat()
                if line.joining_date_snapshot
                else (
                    employee.joining_date.isoformat()
                    if employee and employee.joining_date
                    else ""
                )
            ),
            bank_details=(
                line.bank_details_snapshot
                if line.bank_details_snapshot is not None
                else (employee.bank_details or "" if employee else "")
            ),
            unpaid_days=(
                f"Unpaid days: {line.unpaid_days:g} of {run.unpaid_divisor_days}"
                if line.unpaid_days
                else ""
            ),
            earnings=tuple(earnings),
            deductions=tuple(deductions),
            gross=_money(
                line.gross_minor
                + sum(a.amount_minor for a in adjustments if a.amount_minor > 0),
                currency,
            ),
            total_deductions=_money(
                line.deductions_minor
                + sum(-a.amount_minor for a in adjustments if a.amount_minor < 0),
                currency,
            ),
            net_pay=_money(net, currency),
            payment_label="Payment: "
            + line.paid_status
            + (f" on {line.paid_date.isoformat()}" if line.paid_date else "")
            + (f" ({line.payment_reference})" if line.payment_reference else ""),
        ),
        image=logo_image,
    )
    record_audit(
        session,
        user,
        action="payroll.payslip_download",
        entity_type="payroll_run",
        entity_id=run.id,
        summary=f"Payslip downloaded for {line.employee_name} ({run.month})",
    )
    session.commit()
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": (
                f"attachment; filename=payslip-{line.code}-{run.month}.pdf"
            ),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
