"""In-app notifications for the header NotificationMenu.

Per-user read/unread state; listing lazily raises the backup-due
notification when the prompted-backup interval has elapsed.
"""

from typing import Annotated, cast

from fastapi import APIRouter, Depends, Query
from sqlalchemy import CursorResult, func, select, update
from sqlalchemy.orm import Session

from app.api.deps import SessionDep, UserDep, get_current_user, not_found
from app.api.schemas import NotificationListOut
from app.db.models import Notification, utcnow
from app.services.audit import record_audit
from app.services.notifications import ensure_backup_due_notification

router = APIRouter(
    prefix="/api",
    tags=["notifications"],
    dependencies=[Depends(get_current_user)],
)


def _notification_dict(row: Notification) -> dict[str, object]:
    return {
        "id": row.id,
        "kind": row.kind,
        "title": row.title,
        "body": row.body,
        "view": row.view,
        "entity_type": row.entity_type,
        "entity_id": row.entity_id,
        "read": row.read_at is not None,
        "read_at": row.read_at.isoformat() + "Z" if row.read_at else None,
        "created_at": row.created_at.isoformat() + "Z",
    }


def _unread_count(session: Session, user_id: int) -> int:
    return (
        session.scalar(
            select(func.count(Notification.id)).where(
                Notification.user_id == user_id,
                Notification.read_at.is_(None),
            )
        )
        or 0
    )


@router.get("/notifications", response_model=NotificationListOut)
def list_notifications(
    user: UserDep,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
    unread_only: bool = False,
) -> dict:
    ensure_backup_due_notification(session)
    stmt = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    rows = session.scalars(
        stmt.order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return {
        "items": [_notification_dict(row) for row in rows],
        "unread_count": _unread_count(session, user.id),
    }


@router.post("/notifications/read-all")
def mark_all_notifications_read(user: UserDep, session: SessionDep) -> dict:
    result = session.execute(
        update(Notification)
        .where(
            Notification.user_id == user.id,
            Notification.read_at.is_(None),
        )
        .values(read_at=utcnow())
    )
    marked = cast(CursorResult[object], result).rowcount or 0
    if marked:
        record_audit(
            session,
            user,
            action="notification.read_all",
            entity_type="notification",
            summary=f"Marked {marked} notification(s) as read",
        )
    session.commit()
    return {"ok": True, "marked": marked, "unread_count": 0}


@router.post("/notifications/{notification_id}/read")
def mark_notification_read(
    notification_id: int, user: UserDep, session: SessionDep
) -> dict:
    row = session.scalar(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == user.id,
        )
    )
    if row is None:
        raise not_found("Notification")
    if row.read_at is None:
        row.read_at = utcnow()
        record_audit(
            session,
            user,
            action="notification.read",
            entity_type="notification",
            entity_id=row.id,
            summary=f"Notification read: {row.title}",
        )
        session.commit()
    return {
        "ok": True,
        "item": _notification_dict(row),
        "unread_count": _unread_count(session, user.id),
    }
