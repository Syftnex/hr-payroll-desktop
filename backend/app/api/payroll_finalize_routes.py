"""Payroll finalize, adjustments and payment-marking endpoints."""

from datetime import date
from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, Header
from pydantic import Field
from sqlalchemy import CursorResult, update

from app.api.deps import (
    MAX_MINOR,
    ApiModel,
    DomainError,
    SessionDep,
    conflict,
    get_current_user,
    idempotency_lookup,
    idempotency_store,
    payroll_run_dict,
    require_permission,
)
from app.api.schemas import PayrollRunOut
from app.db.models import PayrollAdjustment, PayrollRun, User, utcnow
from app.services.audit import record_audit
from app.services.notifications import month_label, notify
from app.services.payroll_compute import draft_outdated, paid_leave_conflicts
from app.services.payroll_lifecycle import (
    MAX_ADJUSTMENTS_PER_LINE,
    blocking_warnings,
    get_line,
    get_run,
    require_draft,
    snapshot_for_payslips,
)

router = APIRouter(
    prefix="/api", tags=["payroll"], dependencies=[Depends(get_current_user)]
)


class FinalizeIn(ApiModel):
    confirm: bool = False
    # Explicit acknowledgement is required for blocking warnings.
    warnings_acknowledged: bool = False


@router.post("/payroll/{run_id}/finalize", response_model=PayrollRunOut)
def finalize_payroll(
    run_id: int,
    body: FinalizeIn,
    user: Annotated[User, Depends(require_permission("payroll.finalize"))],
    session: SessionDep,
    idempotency_key: Annotated[str | None, Header()] = None,
) -> dict:
    scope = f"payroll.finalize:{run_id}"
    replay = idempotency_lookup(
        session, user, scope, idempotency_key, body.model_dump()
    )
    if replay is not None:
        return replay
    run = get_run(session, run_id)
    require_draft(run)
    if not body.confirm:
        raise DomainError(
            422, "confirmation_required", "Set confirm=true to finalize payroll"
        )
    # Hard blocks: these can never be acknowledged away.
    if draft_outdated(session, run):
        raise DomainError(
            422,
            "payroll_outdated",
            "Attendance, leave or salary changed after this draft was "
            "generated. Recompute the draft, review it, then finalize.",
        )
    conflicts = paid_leave_conflicts(session, run)
    if conflicts:
        raise DomainError(
            422,
            "payroll_leave_conflict",
            "Resolve the attendance/paid-leave conflict(s) before "
            "finalizing: " + " ".join(conflicts),
        )
    negative = [line for line in run.lines if line.net_minor < 0]
    if negative:
        raise DomainError(
            422,
            "payroll_negative_net",
            "Net pay is negative for "
            + ", ".join(
                f"{line.employee_name} ({line.code})" for line in negative
            )
            + ". Reduce the deductions before finalizing; negative "
            "salary cannot be finalized.",
        )
    blocking = blocking_warnings(run)
    if blocking and not body.warnings_acknowledged:
        raise DomainError(
            422,
            "warnings_not_acknowledged",
            "Payroll has blocking warning(s): "
            + " ".join(blocking)
            + " Set warnings_acknowledged=true to finalize anyway.",
        )
    # Atomic claim prevents concurrent finalization.
    expected_version = run.version or 0
    claim_statement = (
        update(PayrollRun)
        .where(
            PayrollRun.id == run.id,
            PayrollRun.status == "draft",
            PayrollRun.version == expected_version,
        )
        .values(
            status="finalized",
            finalized_at=utcnow(),
            version=expected_version + 1,
        )
    )
    claim = cast(
        CursorResult[object],
        session.execute(
            claim_statement, execution_options={"synchronize_session": False}
        ),
    )
    if claim.rowcount != 1:
        session.rollback()
        replay = idempotency_lookup(
            session, user, scope, idempotency_key, body.model_dump()
        )
        if replay is not None:
            return replay
        raise conflict(
            "Payroll run was already finalized or changed concurrently; "
            "refresh and try again",
            "payroll_finalized",
        )
    session.expire(run, ["status", "finalized_at", "version"])
    snapshot_for_payslips(session, run)
    session.flush()
    notify(
        session,
        kind="payroll_finalized",
        title="Payroll finalized",
        body=(
            f"Payroll for {month_label(run.month)} is finalized for "
            f"{len(run.lines)} employee(s). Payslips can now be downloaded."
        ),
        view="payroll",
        entity_type="payroll_run",
        entity_id=run.id,
        dedupe_key=f"payroll:{run.id}:finalized",
    )
    record_audit(
        session,
        user,
        action="payroll.finalize",
        entity_type="payroll_run",
        entity_id=run.id,
        summary=(
            f"Payroll for {run.month} finalized ({len(run.lines)} employee(s))"
            + (
                f" with {len(blocking)} acknowledged blocking warning(s)"
                if blocking
                else ""
            )
        ),
    )
    response = payroll_run_dict(run)
    idempotency_store(
        session, user, scope, idempotency_key, body.model_dump(), response
    )
    session.commit()
    session.refresh(run)
    return payroll_run_dict(run)


class AdjustmentIn(ApiModel):
    line_id: int
    description: str = Field(min_length=1, max_length=500)
    amount_minor: int = Field(ge=-MAX_MINOR, le=MAX_MINOR)  # signed; non-zero


@router.post(
    "/payroll/{run_id}/adjustments", status_code=201, response_model=PayrollRunOut
)
def add_adjustment(
    run_id: int,
    body: AdjustmentIn,
    user: Annotated[User, Depends(require_permission("payroll.adjust"))],
    session: SessionDep,
) -> dict:
    run = get_run(session, run_id)
    if run.status != "finalized":
        raise conflict(
            "Adjustments are recorded after finalization; edit the draft instead",
            "payroll_not_finalized",
        )
    if body.amount_minor == 0:
        raise DomainError(422, "invalid_amount", "amount_minor must be non-zero")
    if not body.description.strip():
        raise DomainError(422, "validation_error", "Description must not be blank")
    line = get_line(run, body.line_id)
    existing = [a for a in run.adjustments if a.line_id == body.line_id]
    if len(existing) >= MAX_ADJUSTMENTS_PER_LINE:
        raise DomainError(
            422,
            "too_many_adjustments",
            f"A payroll line may have at most {MAX_ADJUSTMENTS_PER_LINE} adjustments",
        )
    if sum(abs(a.amount_minor) for a in existing) + abs(body.amount_minor) > MAX_MINOR:
        raise DomainError(
            422,
            "amount_too_large",
            "Adjustments on a line exceed the maximum total amount",
        )
    session.add(
        PayrollAdjustment(
            run_id=run.id,
            line_id=body.line_id,
            description=body.description.strip(),
            amount_minor=body.amount_minor,
        )
    )
    record_audit(
        session,
        user,
        action="payroll.adjustment",
        entity_type="payroll_run",
        entity_id=run.id,
        summary=(
            f"Adjustment '{body.description.strip()}' recorded on "
            f"{line.employee_name}'s {run.month} payroll line"
        ),
    )
    session.commit()
    session.refresh(run)
    return payroll_run_dict(run)


class PaymentIn(ApiModel):
    paid_status: Literal["paid", "unpaid"]
    paid_date: date | None = None
    payment_reference: str | None = Field(default=None, max_length=200)


@router.post("/payroll/{run_id}/lines/{line_id}/payment", response_model=PayrollRunOut)
def update_payment(
    run_id: int,
    line_id: int,
    body: PaymentIn,
    user: Annotated[User, Depends(require_permission("payroll.payment"))],
    session: SessionDep,
    idempotency_key: Annotated[str | None, Header()] = None,
) -> dict:
    scope = f"payroll.payment:{run_id}:{line_id}"
    request_body = body.model_dump(mode="json")
    replay = idempotency_lookup(session, user, scope, idempotency_key, request_body)
    if replay is not None:
        return replay
    run = get_run(session, run_id)
    if run.status != "finalized":
        raise conflict(
            "Payment can only be marked on a finalized payroll run",
            "payroll_not_finalized",
        )
    line = get_line(run, line_id)
    was_all_paid = bool(run.lines) and all(
        entry.paid_status == "paid" for entry in run.lines
    )
    line.paid_status = body.paid_status
    line.paid_date = body.paid_date if body.paid_status == "paid" else None
    line.payment_reference = body.payment_reference
    session.flush()
    if (
        not was_all_paid
        and run.lines
        and all(entry.paid_status == "paid" for entry in run.lines)
    ):
        notify(
            session,
            kind="payroll_paid",
            title="Payroll paid",
            body=(
                f"Every line of the {month_label(run.month)} payroll is "
                f"marked paid ({len(run.lines)} employee(s))."
            ),
            view="payroll",
            entity_type="payroll_run",
            entity_id=run.id,
        )
    record_audit(
        session,
        user,
        action="payroll.payment",
        entity_type="payroll_run",
        entity_id=run.id,
        summary=(
            f"{line.employee_name}'s {run.month} payroll marked "
            f"{body.paid_status}"
            + (
                f" on {body.paid_date.isoformat()}"
                if body.paid_status == "paid" and body.paid_date
                else ""
            )
        ),
    )
    response = payroll_run_dict(run)
    idempotency_store(session, user, scope, idempotency_key, request_body, response)
    session.commit()
    session.refresh(run)
    return payroll_run_dict(run)
