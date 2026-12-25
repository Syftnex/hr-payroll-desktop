"""Roles & permissions matrix and the audit log.

Access model (default-deny):
- Viewing the matrix needs ``roles.view`` (both roles by default, so
  an operator can see what their role may do); changing it needs
  ``roles.manage``, a locked core administrator capability.
- The audit log needs ``audit.view_all`` for every entry, or
  ``audit.view_own`` (operator default) for only the caller's own
  entries. Holding neither is a 403; own-scope can never be widened
  by query parameters.
"""

from datetime import date, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import InstrumentedAttribute

from app.api.deps import (
    ApiModel,
    DomainError,
    SessionDep,
    UserDep,
    ensure_permission,
    get_current_user,
    require_permission,
)
from app.db.models import AuditLog, RolePermission, User
from app.services.audit import audit_dict, record_audit
from app.services.permissions import (
    CAPABILITY_BY_ID,
    ROLE_IDS,
    effective_permissions,
    has_permission,
    permission_matrix,
)

router = APIRouter(
    prefix="/api", tags=["security"], dependencies=[Depends(get_current_user)]
)


@router.get("/roles/permissions")
def get_role_permissions(
    user: Annotated[User, Depends(require_permission("roles.view"))],
    session: SessionDep,
) -> dict:
    can_edit = has_permission(session, user.role, "roles.manage")
    return permission_matrix(session, can_edit=can_edit)


class PermissionChangeIn(ApiModel):
    role_id: str = Field(max_length=50)
    capability_id: str = Field(max_length=100)
    enabled: bool


class PermissionUpdateIn(ApiModel):
    changes: list[PermissionChangeIn] = Field(min_length=1, max_length=200)


@router.put("/roles/permissions")
def update_role_permissions(
    body: PermissionUpdateIn,
    user: Annotated[User, Depends(require_permission("roles.manage"))],
    session: SessionDep,
) -> dict:
    # Validate every change before mutating anything (bulk rule).
    seen: set[tuple[str, str]] = set()
    prepared: list[tuple[PermissionChangeIn, bool]] = []
    effective = {
        role_id: effective_permissions(session, role_id) for role_id in ROLE_IDS
    }
    for change in body.changes:
        key = (change.role_id, change.capability_id)
        if key in seen:
            raise DomainError(
                422,
                "duplicate_permission_change",
                f"Duplicate change for {change.role_id} / {change.capability_id}",
            )
        seen.add(key)
        cap = CAPABILITY_BY_ID.get(change.capability_id)
        if change.role_id not in ROLE_IDS or cap is None:
            raise DomainError(
                422,
                "unknown_permission",
                f"Unknown role or capability: {change.role_id} / "
                f"{change.capability_id}",
            )
        if cap.locked_for(change.role_id):
            raise DomainError(
                422,
                "permission_locked",
                f"'{cap.label}' is locked for the {change.role_id} role "
                "and cannot be changed",
            )
        prepared.append((change, effective[change.role_id][change.capability_id]))

    applied = 0
    for change, previous in prepared:
        if previous == change.enabled:
            continue
        cap = CAPABILITY_BY_ID[change.capability_id]
        override = session.scalar(
            select(RolePermission).where(
                RolePermission.role == change.role_id,
                RolePermission.capability_id == change.capability_id,
            )
        )
        if change.enabled == cap.default_for(change.role_id):
            # Back to the catalog default: drop the override row.
            if override is not None:
                session.delete(override)
        elif override is None:
            session.add(
                RolePermission(
                    role=change.role_id,
                    capability_id=change.capability_id,
                    enabled=change.enabled,
                    updated_by=user.username,
                )
            )
        else:
            override.enabled = change.enabled
            override.updated_by = user.username
        record_audit(
            session,
            user,
            action="roles.permission_update",
            entity_type="role_permission",
            entity_id=f"{change.role_id}:{change.capability_id}",
            summary=(
                f"{'Granted' if change.enabled else 'Revoked'} "
                f"'{cap.label}' ({change.capability_id}) "
                f"{'to' if change.enabled else 'from'} the "
                f"{change.role_id} role"
            ),
        )
        applied += 1
    session.commit()
    return {**permission_matrix(session, can_edit=True), "applied": applied}


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("/audit-log")
def list_audit_log(
    user: UserDep,
    session: SessionDep,
    search: Annotated[str, Query(max_length=200)] = "",
    action: Annotated[str, Query(max_length=100)] = "",
    entity_type: Annotated[str, Query(max_length=50)] = "",
    actor: Annotated[str, Query(max_length=100)] = "",
    date_from: date | None = None,
    date_to: date | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> dict:
    if has_permission(session, user.role, "audit.view_all"):
        scope = "all"
    elif has_permission(session, user.role, "audit.view_own"):
        scope = "own"
    else:
        ensure_permission(session, user, "audit.view_own")  # raises 403
        scope = "own"  # unreachable; keeps the type checker honest

    base = select(AuditLog)
    if scope == "own":
        # Own entries only — an actor filter cannot widen this.
        base = base.where(AuditLog.actor_id == user.id)
    stmt = base
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if actor:
        stmt = stmt.where(AuditLog.actor_username == actor)
    if date_from is not None:
        stmt = stmt.where(AuditLog.created_at >= date_from)
    if date_to is not None:
        stmt = stmt.where(AuditLog.created_at < date_to + timedelta(days=1))
    if search.strip():
        pattern = f"%{_escape_like(search.strip())}%"
        stmt = stmt.where(
            or_(
                AuditLog.summary.ilike(pattern, escape="\\"),
                AuditLog.action.ilike(pattern, escape="\\"),
                AuditLog.actor_username.ilike(pattern, escape="\\"),
                AuditLog.entity_type.ilike(pattern, escape="\\"),
                AuditLog.entity_id.ilike(pattern, escape="\\"),
            )
        )
    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = session.scalars(
        stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    def distinct(column: InstrumentedAttribute[Any]) -> list[str]:
        values: list[object] = list(
            session.scalars(
                select(column)
                .where(AuditLog.actor_id == user.id)
                .distinct()
                .order_by(column)
                if scope == "own"
                else select(column).distinct().order_by(column)
            ).all()
        )
        return [str(value) for value in values if value]

    return {
        "items": [audit_dict(row) for row in rows],
        "total": total,
        "scope": scope,
        "limit": limit,
        "offset": offset,
        "filters": {
            "actions": distinct(AuditLog.action),
            "entity_types": distinct(AuditLog.entity_type),
            "actors": distinct(AuditLog.actor_username),
        },
    }
