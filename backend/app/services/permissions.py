"""Role permission catalog and effective-permission resolution.

Two roles exist (``admin`` and ``operator``). Every capability below
maps to a real backend authorization check — there are no display-only
rows. Defaults preserve the historical behaviour (administrator:
everything; operator: day-to-day records and payroll preparation, no
configuration, finalization, backup, or user management). Stored
overrides (``role_permissions``) replace a default for that role.

Default-deny: an unknown role or an unknown capability is never
granted, and locked cells cannot be changed through the API:

- Core administrator cells are locked on, so an admin cannot remove
  the access needed to recover the installation (user/role
  management, audit-all, backup restore, updates).
- The same escalation/destructive capabilities are locked off for the
  operator role and cannot be granted to it (granting user or role
  management would let an operator mint an administrator; restore and
  update replace data/program files).
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import RolePermission

ROLES: tuple[tuple[str, str], ...] = (
    ("admin", "Administrator"),
    ("operator", "HR/Payroll operator"),
)
ROLE_IDS = {role_id for role_id, _ in ROLES}


@dataclass(frozen=True)
class Capability:
    id: str
    group_id: str
    group_label: str
    label: str
    operator_default: bool
    sensitive: bool = False
    # Locked cells reject API changes: locked-on for admin core,
    # locked-off for operator escalation/destructive capabilities.
    locked_admin: bool = False
    locked_operator: bool = False

    def default_for(self, role: str) -> bool:
        if role == "admin":
            return True
        if role == "operator":
            return self.operator_default
        return False

    def locked_for(self, role: str) -> bool:
        if role == "admin":
            return self.locked_admin
        if role == "operator":
            return self.locked_operator
        return True


def _cap(
    cap_id: str,
    group: tuple[str, str],
    label: str,
    operator: bool,
    *,
    sensitive: bool = False,
    locked_admin: bool = False,
    locked_operator: bool = False,
) -> Capability:
    return Capability(
        id=cap_id,
        group_id=group[0],
        group_label=group[1],
        label=label,
        operator_default=operator,
        sensitive=sensitive,
        locked_admin=locked_admin,
        locked_operator=locked_operator,
    )


_EMP = ("employees", "Employees")
_ATT = ("attendance-leave", "Attendance & leave")
_PAY = ("payroll-reports", "Payroll & reports")
_SYS = ("system-security", "System & security")

CAPABILITIES: tuple[Capability, ...] = (
    _cap("employees.view", _EMP, "View employees", True),
    _cap("employees.create", _EMP, "Add employees", True),
    _cap("employees.edit", _EMP, "Edit employees", True),
    _cap("employees.archive", _EMP, "Archive & restore employees", True),
    _cap("employees.import", _EMP, "Import employees (CSV)", True, sensitive=True),
    _cap("employees.export", _EMP, "Export employees (CSV)", True, sensitive=True),
    _cap("employees.salary_view", _EMP, "View salary structures", True, sensitive=True),
    _cap("employees.salary_edit", _EMP, "Edit salary structures", True, sensitive=True),
    _cap("attendance.view", _ATT, "View attendance", True),
    _cap("attendance.record", _ATT, "Record attendance", True),
    _cap("attendance.correct", _ATT, "Correct saved attendance", True),
    _cap("attendance.audit_view", _ATT, "View attendance corrections", True),
    _cap("leave.view", _ATT, "View leave requests & summary", True),
    _cap("leave.create", _ATT, "Create leave requests", True),
    _cap("leave.decide", _ATT, "Approve & reject leave", True),
    _cap("payroll.view", _PAY, "View payroll runs", True),
    _cap(
        "payroll.prepare",
        _PAY,
        "Prepare payroll (create, recompute, one-time items)",
        True,
    ),
    _cap("payroll.finalize", _PAY, "Finalize payroll", False, sensitive=True),
    _cap("payroll.adjust", _PAY, "Record payroll adjustments", False, sensitive=True),
    _cap("payroll.payment", _PAY, "Mark payroll paid / unpaid", False, sensitive=True),
    _cap("payroll.payslip", _PAY, "Download payslips", True, sensitive=True),
    _cap("reports.view", _PAY, "Download reports (CSV/PDF)", True, sensitive=True),
    _cap("export.all", _PAY, "Export all data (ZIP)", False, sensitive=True),
    _cap(
        "company.settings",
        _SYS,
        "Change company settings, logo, holidays & leave categories",
        False,
        sensitive=True,
    ),
    _cap("backup.create", _SYS, "Create backups", False, sensitive=True),
    _cap(
        "backup.config",
        _SYS,
        "Configure & run scheduled backups",
        False,
        sensitive=True,
    ),
    _cap(
        "backup.restore",
        _SYS,
        "Restore a backup",
        False,
        sensitive=True,
        locked_admin=True,
        locked_operator=True,
    ),
    _cap(
        "users.manage",
        _SYS,
        "Manage users",
        False,
        sensitive=True,
        locked_admin=True,
        locked_operator=True,
    ),
    _cap("roles.view", _SYS, "View roles & permissions", True),
    _cap(
        "roles.manage",
        _SYS,
        "Change role permissions",
        False,
        sensitive=True,
        locked_admin=True,
        locked_operator=True,
    ),
    _cap("audit.view_own", _SYS, "View own audit entries", True),
    _cap(
        "audit.view_all",
        _SYS,
        "View the full audit log",
        False,
        sensitive=True,
        locked_admin=True,
    ),
    _cap(
        "update.manage",
        _SYS,
        "Verify & apply signed updates",
        False,
        sensitive=True,
        locked_admin=True,
        locked_operator=True,
    ),
)

CAPABILITY_BY_ID = {cap.id: cap for cap in CAPABILITIES}


def effective_permissions(session: Session, role: str) -> dict[str, bool]:
    """Capability -> enabled for ``role`` (default-deny for unknowns)."""
    if role not in ROLE_IDS:
        return {cap.id: False for cap in CAPABILITIES}
    overrides = {
        row.capability_id: row.enabled
        for row in session.scalars(
            select(RolePermission).where(RolePermission.role == role)
        ).all()
        if row.capability_id in CAPABILITY_BY_ID
    }
    result: dict[str, bool] = {}
    for cap in CAPABILITIES:
        if cap.locked_for(role):
            # Locked cells always resolve to their default, even if a
            # stale/tampered override row exists.
            result[cap.id] = cap.default_for(role)
        else:
            result[cap.id] = overrides.get(cap.id, cap.default_for(role))
    return result


def has_permission(session: Session, role: str, capability_id: str) -> bool:
    if capability_id not in CAPABILITY_BY_ID:
        return False
    return effective_permissions(session, role).get(capability_id, False)


def permission_matrix(session: Session, *, can_edit: bool) -> dict[str, object]:
    """Matrix payload for the PermissionMatrix UI component."""
    effective = {
        role_id: effective_permissions(session, role_id) for role_id, _ in ROLES
    }
    groups: list[dict[str, object]] = []
    capabilities: list[dict[str, object]] = []
    for cap in CAPABILITIES:
        if not groups or groups[-1]["id"] != cap.group_id:
            capabilities = []
            groups.append(
                {
                    "id": cap.group_id,
                    "label": cap.group_label,
                    "capabilities": capabilities,
                }
            )
        cells: dict[str, object] = {}
        for role_id, _label in ROLES:
            locked = cap.locked_for(role_id)
            cell: dict[str, object] = {
                "enabled": effective[role_id][cap.id],
                "source": "locked" if locked else "explicit",
                "editable": bool(can_edit and not locked),
            }
            if locked and role_id == "admin":
                cell["reason"] = "Core administrator permission — locked on"
            elif locked:
                cell["reason"] = "Administrator-only — cannot be granted to Operator"
            cells[role_id] = cell
        capabilities.append(
            {
                "id": cap.id,
                "label": cap.label,
                "sensitive": cap.sensitive,
                "cells": cells,
            }
        )
    return {
        "roles": [{"id": role_id, "label": label} for role_id, label in ROLES],
        "groups": groups,
        "can_edit": can_edit,
    }
