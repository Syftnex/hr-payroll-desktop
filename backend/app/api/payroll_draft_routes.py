"""Payroll draft endpoints: list, create, recompute, one-time items."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import func, select

from app.api.deps import (
    MAX_MINOR,
    ApiModel,
    DomainError,
    LimitParam,
    OffsetParam,
    SessionDep,
    conflict,
    get_current_user,
    month_bounds,
    payroll_run_dict,
    require_company,
    require_permission,
)
from app.api.schemas import PayrollListOut, PayrollRunOut
from app.db.models import PayrollLineComponent, PayrollRun, User
from app.services.audit import record_audit
from app.services.notifications import month_label, notify
from app.services.payroll_calc import (
    Component,
    as_component_kind,
    totals_from_components,
)
from app.services.payroll_compute import (
    compute_lines,
    draft_outdated,
    inputs_fingerprint,
)
from app.services.payroll_lifecycle import (
    MAX_ONE_TIME_PER_LINE,
    claim_draft_mutation,
    get_line,
    get_run,
    require_draft,
)

router = APIRouter(
    prefix="/api", tags=["payroll"], dependencies=[Depends(get_current_user)]
)


@router.get("/payroll", response_model=PayrollListOut)
def list_payroll(
    user: Annotated[User, Depends(require_permission("payroll.view"))],
    session: SessionDep,
    limit: LimitParam = 500,
    offset: OffsetParam = 0,
) -> dict:
    total = session.scalar(select(func.count(PayrollRun.id))) or 0
    runs = session.scalars(
        select(PayrollRun)
        .order_by(PayrollRun.month.desc(), PayrollRun.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return {
        "items": [
            payroll_run_dict(
                run, detail=False, outdated=draft_outdated(session, run)
            )
            for run in runs
        ],
        "total": total,
    }


class PayrollCreateIn(ApiModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    unpaid_divisor_days: int | None = Field(default=None, ge=1, le=366)


@router.post("/payroll", status_code=201, response_model=PayrollRunOut)
def create_payroll(
    body: PayrollCreateIn,
    user: Annotated[User, Depends(require_permission("payroll.prepare"))],
    session: SessionDep,
) -> dict:
    month_bounds(body.month)
    if session.scalar(select(PayrollRun).where(PayrollRun.month == body.month)):
        raise conflict(
            f"A payroll run already exists for {body.month}", "duplicate_payroll_month"
        )
    company = require_company(session)
    run = PayrollRun(
        month=body.month,
        status="draft",
        currency=company.currency,
        unpaid_divisor_days=body.unpaid_divisor_days or company.unpaid_divisor_days,
        unpaid_leave_day_count=company.unpaid_leave_day_count,
    )
    session.add(run)
    session.flush()
    run.warnings = compute_lines(session, run)
    run.inputs_fingerprint = inputs_fingerprint(session, run)
    session.flush()
    notify(
        session,
        kind="payroll_draft_ready",
        title="Payroll draft ready",
        body=(
            f"Draft payroll for {month_label(run.month)} is ready to review: "
            f"{len(run.lines)} employee(s)"
            + (
                f", {len(run.warnings)} warning(s) to check."
                if run.warnings
                else ", no warnings."
            )
        ),
        view="payroll",
        entity_type="payroll_run",
        entity_id=run.id,
        dedupe_key=f"payroll:{run.id}:draft",
    )
    record_audit(
        session,
        user,
        action="payroll.create",
        entity_type="payroll_run",
        entity_id=run.id,
        summary=(
            f"Draft payroll created for {run.month} "
            f"({len(run.lines)} employee(s), {len(run.warnings)} warning(s))"
        ),
    )
    session.commit()
    session.refresh(run)
    return payroll_run_dict(run)


@router.get("/payroll/{run_id}", response_model=PayrollRunOut)
def get_payroll(
    run_id: int,
    user: Annotated[User, Depends(require_permission("payroll.view"))],
    session: SessionDep,
) -> dict:
    run = get_run(session, run_id)
    return payroll_run_dict(run, outdated=draft_outdated(session, run))


class RecomputeIn(ApiModel):
    # divisor visible and editable before finalization.
    unpaid_divisor_days: int | None = Field(default=None, ge=1, le=366)
    unpaid_leave_day_count: Literal["working", "calendar"] | None = None


@router.post("/payroll/{run_id}/recompute", response_model=PayrollRunOut)
def recompute_payroll(
    run_id: int,
    user: Annotated[User, Depends(require_permission("payroll.prepare"))],
    session: SessionDep,
    body: RecomputeIn | None = None,
) -> dict:
    run = get_run(session, run_id)
    require_draft(run)
    if body and body.unpaid_divisor_days:
        run.unpaid_divisor_days = body.unpaid_divisor_days
    if body and body.unpaid_leave_day_count:
        run.unpaid_leave_day_count = body.unpaid_leave_day_count
    one_time: dict[int, list[Component]] = {}
    payment: dict[int, tuple[str, date | None, str | None]] = {}
    for line in run.lines:
        one_time[line.employee_id] = [
            Component(
                c.name, as_component_kind(c.kind), c.amount_minor, is_one_time=True
            )
            for c in line.components
            if c.is_one_time
        ]
        payment[line.employee_id] = (
            line.paid_status,
            line.paid_date,
            line.payment_reference,
        )
    claim_draft_mutation(session, run)
    run.lines = []
    session.flush()
    run.warnings = compute_lines(session, run, one_time, payment)
    run.inputs_fingerprint = inputs_fingerprint(session, run)
    record_audit(
        session,
        user,
        action="payroll.recompute",
        entity_type="payroll_run",
        entity_id=run.id,
        summary=f"Draft payroll for {run.month} recomputed",
    )
    session.commit()
    session.refresh(run)
    return payroll_run_dict(run)


class OneTimeIn(ApiModel):
    description: str = Field(min_length=1, max_length=200)
    kind: Literal["earning", "deduction"]
    amount_minor: int = Field(gt=0, le=MAX_MINOR)


@router.post("/payroll/{run_id}/lines/{line_id}/one-time", response_model=PayrollRunOut)
def add_one_time(
    run_id: int,
    line_id: int,
    body: OneTimeIn,
    user: Annotated[User, Depends(require_permission("payroll.prepare"))],
    session: SessionDep,
) -> dict:
    run = get_run(session, run_id)
    require_draft(run)
    if not body.description.strip():
        raise DomainError(422, "validation_error", "Description must not be blank")
    line = get_line(run, line_id)
    existing_one_time = [c for c in line.components if c.is_one_time]
    if len(existing_one_time) >= MAX_ONE_TIME_PER_LINE:
        raise DomainError(
            422,
            "too_many_one_time_items",
            f"A payroll line may have at most {MAX_ONE_TIME_PER_LINE} one-time items",
        )
    if sum(c.amount_minor for c in existing_one_time) + body.amount_minor > MAX_MINOR:
        raise DomainError(
            422,
            "amount_too_large",
            "One-time items on a line exceed the maximum total amount",
        )
    claim_draft_mutation(session, run)
    line.components.append(
        PayrollLineComponent(
            name=body.description.strip(),
            kind=body.kind,
            amount_minor=body.amount_minor,
            is_one_time=True,
        )
    )
    session.flush()
    gross, deductions, net = totals_from_components(
        line.basic_minor,
        [
            Component(c.name, as_component_kind(c.kind), c.amount_minor)
            for c in line.components
        ],
    )
    line.gross_minor, line.deductions_minor, line.net_minor = gross, deductions, net
    # Refresh the negative-net warning for this line immediately.
    negative = f"Net pay is negative for {line.employee_name} ({line.code})."
    warnings = [w for w in run.warnings if w != negative]
    if net < 0:
        warnings.append(negative)
    run.warnings = warnings
    record_audit(
        session,
        user,
        action="payroll.one_time_item",
        entity_type="payroll_run",
        entity_id=run.id,
        summary=(
            f"One-time {body.kind} '{body.description.strip()}' added to "
            f"{line.employee_name}'s {run.month} payroll line"
        ),
    )
    session.commit()
    session.refresh(run)
    return payroll_run_dict(run)
