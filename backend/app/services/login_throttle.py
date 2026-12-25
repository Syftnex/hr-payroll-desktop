"""Persistent login throttling (item 4).

Failures are rows in ``login_attempts``, not process memory, so
restarting the backend does not reset the lockout. Two limits apply
over a sliding window:

- per username: ``MAX_FAILURES_PER_USERNAME`` failures;
- global: ``MAX_FAILURES_GLOBAL`` failures across all usernames, so
  rotating usernames (or probing which exist) is also throttled.

Expired rows are deleted on every login attempt (cleanup), keeping
the table bounded by the window. Attempts made while throttled are
not recorded, so the lockout cannot be extended indefinitely by
continued probing. A successful sign-in clears that username's
failures (the global count keeps other usernames' failures).

Honest limit: someone with write access to the database file can
delete these rows; throttling slows online guessing through the
API, it is not a substitute for filesystem permissions/encryption.
"""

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
