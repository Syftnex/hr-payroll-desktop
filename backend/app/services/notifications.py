"""In-app notifications: creation (fan-out per user) and derived events.

Events: leave pending/approved/rejected, payroll draft ready/finalized/
paid, backup due/scheduled, employee limit reached, attendance
corrections. Fan-out is permission-scoped: only users holding the
capability relevant to the event get a row (field-level authz — a
user whose payroll access was revoked must not keep receiving payroll
totals in notification bodies). Read/unread state is per user; the
actor is included when they hold the capability, so on a
single-admin desktop the activity is still visible. Callers commit,
except the lazy backup-due check which commits what it creates.
"""

import calendar

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.db.models import EMPLOYEE_LIMIT, Employee, Notification, User, utcnow
from app.services.backup import backup_status
from app.services.permissions import has_permission


def month_label(month: str) -> str:
    """'2026-12' -> 'December 2026' (falls back to the raw value)."""
    parts = month.split("-")
    if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
        number = int(parts[1])
        if 1 <= number <= 12:
            return f"{calendar.month_name[number]} {parts[0]}"
    return month


# Event kind -> capabilities, any one of which makes the event
# relevant to a user. Unknown kinds are administrator-only
# (default deny) rather than broadcast.
KIND_PERMISSIONS: dict[str, tuple[str, ...]] = {
    "leave_pending": ("leave.decide",),
    "leave_approved": ("leave.view",),
    "leave_rejected": ("leave.view",),
    "payroll_draft_ready": ("payroll.view",),
    "payroll_finalized": ("payroll.view",),
    "payroll_paid": ("payroll.view",),
    "backup_due": ("backup.create", "backup.config"),
    "backup_scheduled": ("backup.create", "backup.config"),
    "employee_limit_reached": ("employees.view",),
    "attendance_correction": ("attendance.audit_view",),
}


def _relevant(session: Session, user: User, kind: str) -> bool:
    capabilities = KIND_PERMISSIONS.get(kind)
    if capabilities is None:
        return user.role == "admin"
    return any(
        has_permission(session, user.role, capability) for capability in capabilities
    )


def notify(
    session: Session,
    *,
    kind: str,
    title: str,
    body: str | None = None,
    view: str = "dashboard",
    entity_type: str | None = None,
    entity_id: int | None = None,
    dedupe_key: str | None = None,
) -> int:
    """Add one notification row per relevant user; caller commits.

    With ``dedupe_key``, users who already have that key are skipped,
    so a state-derived event notifies once per condition.
    """
    created = 0
    for user in session.scalars(select(User).order_by(User.id)).all():
        if not _relevant(session, user, kind):
            continue
        if dedupe_key is not None and session.scalar(
            select(Notification.id).where(
                Notification.user_id == user.id,
                Notification.dedupe_key == dedupe_key,
            )
        ):
            continue
        session.add(
            Notification(
                user_id=user.id,
                kind=kind,
                title=title,
                body=body,
                view=view,
                entity_type=entity_type,
                entity_id=entity_id,
                dedupe_key=dedupe_key,
            )
        )
        created += 1
    if created:
        session.flush()
    return created


def ensure_backup_due_notification(session: Session) -> bool:
    """Lazily raise 'backup due' when the prompted-backup interval has
    elapsed. The dedupe key ties it to the last backup (or never) and
    the interval, so marking it read does not re-notify until a backup
    is taken and the next interval elapses."""
    status = backup_status(session)
    if not status["backup_due"]:
        return False
    last = status["last_backup_at"]
    if last:
        body = (
            f"Last backup was {status['days_since_backup']} day(s) ago; "
            f"backups are due every {status['due_after_days']} day(s). "
            "Open Settings > Backup & restore to take one."
        )
    else:
        body = (
            "No backup has been taken yet. Open Settings > Backup & "
            "restore to take the first one."
        )
    created = notify(
        session,
        kind="backup_due",
        title="Backup due",
        body=body,
        view="settings",
        entity_type="backup",
        dedupe_key=f"backup_due:{last or 'never'}:{status['due_after_days']}",
    )
    if created:
        session.commit()
    return bool(created)


def resolve_backup_due_notifications(session: Session) -> None:
    """A backup was taken: unread backup-due notifications are done."""
    session.execute(
        update(Notification)
        .where(Notification.kind == "backup_due", Notification.read_at.is_(None))
        .values(read_at=utcnow())
    )


def notify_employee_limit_if_reached(session: Session, before_count: int) -> bool:
    """Notify once when the active count crosses to the edition limit."""
    if before_count >= EMPLOYEE_LIMIT:
        return False
    active_count = (
        session.scalar(
            select(func.count(Employee.id)).where(Employee.status == "active")
        )
        or 0
    )
    if active_count < EMPLOYEE_LIMIT:
        return False
    notify(
        session,
        kind="employee_limit_reached",
        title="Employee limit reached",
        body=(
            f"The free HR Payroll limit of {EMPLOYEE_LIMIT} active "
            "employees is reached. Archive an employee or upgrade to add "
            "more; existing records stay fully accessible."
        ),
        view="employees",
        entity_type="employee",
    )
    return True
