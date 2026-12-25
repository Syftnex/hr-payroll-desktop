"""Persistent login throttling."""

from datetime import datetime, timedelta
from typing import cast

from sqlalchemy import CursorResult, delete, func, select
from sqlalchemy.orm import Session

from app.db.models import LoginAttempt, utcnow

MAX_FAILURES_PER_USERNAME = 10
MAX_FAILURES_GLOBAL = 30
WINDOW = timedelta(minutes=5)


def normalize_username(username: str) -> str:
    return username.strip().lower()[:100]


def cleanup_expired(session: Session, now: datetime | None = None) -> int:
    """Delete attempts older than the window; return rows removed."""
    cutoff = (now or utcnow()) - WINDOW
    result = cast(
        CursorResult[object],
        session.execute(
            delete(LoginAttempt).where(LoginAttempt.attempted_at <= cutoff)
        ),
    )
    return int(result.rowcount or 0)


def is_throttled(session: Session, username: str, now: datetime | None = None) -> bool:
    """True when the per-username or global limit is reached.

    Cleans up expired rows first (caller commits). Counts only
    failures inside the window, so the lock lifts as failures age
    out even if cleanup has not run.
    """
    now = now or utcnow()
    cleanup_expired(session, now)
    cutoff = now - WINDOW
    per_user = session.scalar(
        select(func.count())
        .select_from(LoginAttempt)
        .where(
            LoginAttempt.username_key == normalize_username(username),
            LoginAttempt.attempted_at > cutoff,
        )
    )
    if (per_user or 0) >= MAX_FAILURES_PER_USERNAME:
        return True
    total = session.scalar(
        select(func.count())
        .select_from(LoginAttempt)
        .where(LoginAttempt.attempted_at > cutoff)
    )
    return (total or 0) >= MAX_FAILURES_GLOBAL


def record_failure(
    session: Session, username: str, now: datetime | None = None
) -> None:
    """Record one failed attempt (caller commits with the audit row)."""
    now = now or utcnow()
    cleanup_expired(session, now)
    session.add(
        LoginAttempt(username_key=normalize_username(username), attempted_at=now)
    )


def clear_failures(session: Session, username: str) -> None:
    """Clear a username's failures after a successful sign-in."""
    session.execute(
        delete(LoginAttempt).where(
            LoginAttempt.username_key == normalize_username(username)
        )
    )
