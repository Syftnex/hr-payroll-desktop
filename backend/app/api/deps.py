"""Shared API dependencies, domain errors and serializers."""

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, TypeVar, cast, overload
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Depends, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.dates import month_bounds  # noqa: F401  (re-exported)
from app.core.errors import DomainError, conflict
from app.core.errors import not_found as not_found  # noqa: F401  (re-exported)
from app.core.security import hash_token
from app.db.models import (
    Company,
    Employee,
    IdempotencyKey,
    LeaveCategory,
    LeaveRequest,
    PayrollRun,
    SessionToken,
    User,
    utcnow,
)
from app.db.session import get_session
from app.services.company import require_company  # noqa: F401  (re-exported)
from app.services.permissions import effective_permissions, has_permission


class ApiModel(BaseModel):
    """Request body base: unknown fields are rejected, never ignored
    (standards: allowlist request fields at entry)."""

    model_config = ConfigDict(extra="forbid")


# Money bound: integer minor units far beyond any free HR Payroll
# salary, while sums of capped component lists stay inside SQLite's
# signed 64-bit integers instead of overflowing into a 500.
MAX_MINOR = 10**15


# auto_error=False keeps the RFC 9457 401 contract; declaring the scheme
# documents authentication in OpenAPI (standards: api-design).
bearer_scheme = HTTPBearer(auto_error=False)

# Session cookie (defence in depth vs. token theft): login/setup also
# set the session token as an HttpOnly cookie so the frontend never has
# to persist it in web storage (XSS cannot read an HttpOnly cookie).
# SameSite=Strict keeps cross-site requests from carrying it at all;
# on top of that, cookie-authenticated mutations must send the custom
# header below — a cross-site form/fetch cannot add custom headers
# without a CORS preflight this loopback API never approves, so the
# pair is the CSRF defence. Bearer auth is not ambient (the caller
# sets the header explicitly), so it needs no CSRF header.
# ``secure`` is deliberately False: the backend serves plain HTTP on
# loopback only (127.0.0.1, enforced by the config validator), and a
# Secure cookie would be dropped by some webviews on that origin.
SESSION_COOKIE_NAME = "hrpayroll_session"
SESSION_COOKIE_MAX_AGE = 7 * 24 * 60 * 60  # matches the 7-day token expiry
CSRF_HEADER_NAME = "x-hrpayroll-request"
_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def set_session_cookie(response: Response, token: str) -> None:
    """Attach the HttpOnly session cookie to a login/setup response."""
    response.set_cookie(
        SESSION_COOKIE_NAME,
        token,
        max_age=SESSION_COOKIE_MAX_AGE,
        path="/api",
        httponly=True,
        samesite="strict",
    )


def clear_session_cookie(response: Response) -> None:
    """Expire the session cookie (logout); attributes must match set."""
    response.delete_cookie(
        SESSION_COOKIE_NAME,
        path="/api",
        httponly=True,
        samesite="strict",
    )


def _resolve_session_user(session: Session, token: str | None) -> User | None:
    """User for a session token (bearer or cookie), or None; enforces expiry + idle lock.

    Absolute expiry is ``expires_at``; idle auto-lock compares
    ``last_seen_at`` (falling back to ``created_at`` for tokens issued
    before idle tracking) against the company ``auto_lock_minutes``
    setting (0 disables idle lock). A locked/expired token row is
    deleted so it cannot be revived. ``last_seen_at`` is refreshed at
    most once a minute to avoid a write per request.
    """
    if token is None or not token.strip():
        return None
    row = session.scalar(
        select(SessionToken).where(SessionToken.token_hash == hash_token(token.strip()))
    )
    if row is None:
        return None
    now = utcnow()
    if row.expires_at < now:
        session.delete(row)
        session.commit()
        return None
    company = session.scalar(select(Company).order_by(Company.id))
    auto_lock = company.auto_lock_minutes if company else 15
    last_seen = row.last_seen_at or row.created_at
    if auto_lock > 0 and now - last_seen > timedelta(minutes=auto_lock):
        session.delete(row)
        session.commit()
        return None
    user = session.get(User, row.user_id)
    if user is None:
        return None
    if row.last_seen_at is None or now - row.last_seen_at > timedelta(seconds=60):
        row.last_seen_at = now
        session.commit()
    return user


def _bearer_token(
    credentials: HTTPAuthorizationCredentials | None,
) -> str | None:
    if credentials is None or not credentials.credentials.strip():
        return None
    return credentials.credentials.strip()


def get_current_user(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(bearer_scheme)
    ] = None,
) -> User:
    """Authenticated user from the Bearer header OR the session cookie.

    A supplied Bearer header is authoritative (an invalid one is a
    401, never a silent fall-back to the cookie). Cookie-authenticated
    mutations additionally require the custom CSRF header; see
    SESSION_COOKIE_NAME. Safe methods (GET/HEAD/OPTIONS) need no
    header — they must not mutate state.
    """
    bearer = _bearer_token(credentials)
    if bearer is not None:
        user = _resolve_session_user(session, bearer)
    else:
        cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
        user = _resolve_session_user(session, cookie_token)
        if (
            user is not None
            and request.method.upper() in _MUTATING_METHODS
            and not request.headers.get(CSRF_HEADER_NAME)
        ):
            raise DomainError(
                403,
                "csrf_failed",
                "Cookie-authenticated requests must send the "
                "X-HRPayroll-Request header",
            )
    if user is None:
        raise DomainError(401, "unauthorized", "Session expired or invalid")
    return user


def get_optional_user(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(bearer_scheme)
    ] = None,
) -> User | None:
    """Authenticated user when a valid token is supplied, else None.

    Accepts the Bearer header or the session cookie. For endpoints
    that are reachable unauthenticated but must not leak installation
    details (setup status): callers redact unless this returns a
    user. Read-only use only, so no CSRF header is required here.
    """
    token = _bearer_token(credentials) or request.cookies.get(SESSION_COOKIE_NAME)
    return _resolve_session_user(session, token)


def active_employee_count(session: Session) -> int:
    return (
        session.scalar(
            select(func.count(Employee.id)).where(Employee.status == "active")
        )
        or 0
    )


def _d(value: date | None) -> str | None:
    return value.isoformat() if value else None


def _dt(value: datetime | None) -> str | None:
    return value.isoformat() + "Z" if value else None


@overload
def company_dict(company: Company) -> dict[str, object]: ...


@overload
def company_dict(company: None) -> None: ...


def company_dict(company: Company | None) -> dict[str, object] | None:
    if company is None:
        return None
    return {
        "id": company.id,
        "name": company.name,
        "address": company.address,
        "phone": company.phone,
        "email": company.email,
        "currency": company.currency,
        "timezone": company.timezone,
        "working_days": company.working_days,
        "unpaid_divisor_days": company.unpaid_divisor_days,
        "auto_lock_minutes": company.auto_lock_minutes,
        "payroll_period": company.payroll_period,
        "unpaid_leave_day_count": company.unpaid_leave_day_count,
        "has_logo": company.logo_path is not None,
        # Authenticated endpoint; frontend must fetch with Bearer token.
        "logo_url": "/api/company/logo" if company.logo_path else None,
    }


def user_dict(user: User, session: Session | None = None) -> dict[str, object]:
    data: dict[str, object] = {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "role": user.role,
    }
    if session is not None:
        # Effective capability ids, so the UI can show/hide actions the
        # backend would allow (the backend still enforces every call).
        data["permissions"] = sorted(
            cap
            for cap, enabled in effective_permissions(session, user.role).items()
            if enabled
        )
    return data


def employee_dict(
    emp: Employee, *, include_sensitive: bool = True
) -> dict[str, object]:
    """Employee payload; CNIC/bank are redacted (null) unless the
    caller holds ``employees.salary_view`` (field-level authz)."""
    return {
        "id": emp.id,
        "code": emp.code,
        "name": emp.name,
        "phone": emp.phone,
        "email": emp.email,
        "joining_date": _d(emp.joining_date),
        "department": emp.department,
        "designation": emp.designation,
        "status": emp.status,
        "salary_basis": emp.salary_basis,
        "cnic": emp.cnic if include_sensitive else None,
        "address": emp.address,
        "bank_details": emp.bank_details if include_sensitive else None,
        "emergency_contact": emp.emergency_contact,
    }


def leave_dict(req: LeaveRequest, session: Session) -> dict[str, object]:
    emp = session.get(Employee, req.employee_id)
    cat = session.get(LeaveCategory, req.category_id)
    return {
        "id": req.id,
        "employee_id": req.employee_id,
        "employee_name": emp.name if emp else None,
        "category_id": req.category_id,
        "category_name": cat.name if cat else None,
        "start_date": _d(req.start_date),
        "end_date": _d(req.end_date),
        "days": req.days,
        "status": req.status,
        "notes": req.notes,
    }


def payroll_run_dict(run: PayrollRun, *, detail: bool = True) -> dict[str, object]:
    adjustments_total = sum(a.amount_minor for a in run.adjustments)
    data: dict[str, object] = {
        "id": run.id,
        "month": run.month,
        "status": run.status,
        "currency": run.currency,
        "unpaid_divisor_days": run.unpaid_divisor_days,
        "unpaid_leave_day_count": run.unpaid_leave_day_count,
        "warnings": run.warnings,
        "totals": {
            "gross_minor": sum(line.gross_minor for line in run.lines),
            "deductions_minor": sum(line.deductions_minor for line in run.lines),
            "net_minor": sum(line.net_minor for line in run.lines) + adjustments_total,
            "adjustments_minor": adjustments_total,
        },
        "created_at": _dt(run.created_at),
        "finalized_at": _dt(run.finalized_at),
    }
    if detail:
        data["lines"] = [
            {
                "id": line.id,
                "employee_id": line.employee_id,
                "employee_name": line.employee_name,
                "code": line.code,
                "basic_minor": line.basic_minor,
                "gross_minor": line.gross_minor,
                "deductions_minor": line.deductions_minor,
                "net_minor": line.net_minor,
                "unpaid_days": line.unpaid_days,
                "components": [
                    {
                        "name": c.name,
                        "kind": c.kind,
                        "amount_minor": c.amount_minor,
                    }
                    for c in line.components
                ],
                "paid_status": line.paid_status,
                "paid_date": _d(line.paid_date),
                "payment_reference": line.payment_reference,
            }
            for line in run.lines
        ]
        data["adjustments"] = [
            {
                "id": adj.id,
                "line_id": adj.line_id,
                "description": adj.description,
                "amount_minor": adj.amount_minor,
                "created_at": _dt(adj.created_at),
            }
            for adj in run.adjustments
        ]
    return data


def company_today(session: Session) -> date:
    """Today in the company time zone (local calendar date, not server)."""
    company = session.scalar(select(Company).order_by(Company.id))
    if company is not None:
        try:
            return datetime.now(ZoneInfo(company.timezone)).date()
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return datetime.now(UTC).date()


def ensure_permission(session: Session, user: User, capability_id: str) -> None:
    """Default-deny capability check for conditional enforcement
    (e.g. attendance correction inside a bulk save)."""
    if not has_permission(session, user.role, capability_id):
        raise DomainError(
            403,
            "forbidden",
            f"This action requires the '{capability_id}' permission",
        )


def require_permission(capability_id: str) -> Callable[..., User]:
    """Dependency factory: authenticated user holding ``capability_id``
    under the role's effective (default + override) permissions."""

    def dependency(
        user: Annotated[User, Depends(get_current_user)],
        session: Annotated[Session, Depends(get_session)],
    ) -> User:
        ensure_permission(session, user, capability_id)
        return user

    return dependency


SessionDep = Annotated[Session, Depends(get_session)]
UserDep = Annotated[User, Depends(get_current_user)]


def can_view_sensitive_employee_fields(session: Session, user: User) -> bool:
    return has_permission(session, user.role, "employees.salary_view")


# Bounded collection pagination (standards: bounded limit). Defaults
# stay generous for this local single-company app; the bound exists
# so a collection response can never grow without limit.
LimitParam = Annotated[int, Query(ge=1, le=1000)]
OffsetParam = Annotated[int, Query(ge=0, le=100_000)]


_SelectT = TypeVar("_SelectT")


def paginate(stmt: Select[_SelectT], limit: int, offset: int) -> Select[_SelectT]:
    return stmt.limit(limit).offset(offset)


# ------------------------------------------------------------ idempotency
def idempotency_lookup(
    session: Session,
    user: User,
    scope: str,
    key: str | None,
    request_body: object,
) -> dict[str, object] | None:
    """Stored response for a replayed Idempotency-Key, else None.

    Same key + same body replays; same key + different body is a
    409 so a key can never silently mean two operations.
    """
    if not key:
        return None
    if len(key) > 200:
        raise DomainError(422, "invalid_idempotency_key", "Idempotency-Key is too long")
    row = session.scalar(
        select(IdempotencyKey).where(
            IdempotencyKey.user_id == user.id,
            IdempotencyKey.scope == scope,
            IdempotencyKey.key == key,
        )
    )
    if row is None:
        return None
    if row.request_hash != _request_hash(request_body):
        raise conflict(
            "Idempotency-Key was already used with a different request",
            "idempotency_conflict",
        )
    # Stored by idempotency_store from a dict response.
    return cast(dict[str, object], json.loads(row.response_json))


def idempotency_store(
    session: Session,
    user: User,
    scope: str,
    key: str | None,
    request_body: object,
    response: dict[str, object],
) -> None:
    """Record the response in the caller's transaction (no commit)."""
    if not key:
        return
    session.add(
        IdempotencyKey(
            user_id=user.id,
            scope=scope,
            key=key,
            request_hash=_request_hash(request_body),
            response_json=json.dumps(response),
            status_code=200,
        )
    )


def _request_hash(request_body: object) -> str:
    canonical = json.dumps(request_body, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()
