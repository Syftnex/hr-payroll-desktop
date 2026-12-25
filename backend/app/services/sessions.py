"""Session token issuing, shared by first-run setup and login."""

from datetime import timedelta

from sqlalchemy.orm import Session

from app.core.security import hash_token, new_token
from app.db.models import SessionToken, User, utcnow


def issue_token(session: Session, user: User) -> str:
    token = new_token()
    session.add(
        SessionToken(
            token_hash=hash_token(token),
            user_id=user.id,
            expires_at=utcnow() + timedelta(days=7),
            last_seen_at=utcnow(),
        )
    )
    session.commit()
    return token
