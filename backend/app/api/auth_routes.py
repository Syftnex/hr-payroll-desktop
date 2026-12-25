"""Login, logout and current-user endpoints.

Split out of the former ``core_routes`` module without behaviour
change. Login throttling stays persistent
(``app.services.login_throttle``): failures are database rows, so
restarting the backend does not reset the lockout.
"""

from typing import Annotated

from fastapi import APIRouter, Cookie, Header, Response
from pydantic import Field
from sqlalchemy import select

from app.api.deps import (
    SESSION_COOKIE_NAME,
    ApiModel,
    DomainError,
    SessionDep,
    UserDep,
    clear_session_cookie,
    company_dict,
    set_session_cookie,
    user_dict,
)
from app.api.schemas import AuthOut, MeOut, OkOut
from app.core.security import hash_password, hash_token, verify_password
from app.db.models import Company, SessionToken, User
from app.services.audit import record_audit
from app.services.login_throttle import clear_failures, is_throttled, record_failure
from app.services.sessions import issue_token

router = APIRouter(prefix="/api", tags=["core"])


class LoginIn(ApiModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)


# Verified against when the username does not exist, so login timing
# does not reveal which usernames are registered.
_DUMMY_PASSWORD_HASH = hash_password("not-a-real-password")

# Login throttling is persistent (app.services.login_throttle):
# failures are database rows counted per username and globally over
# a sliding window, so restarting the backend does not reset the
# lockout and rotating usernames does not bypass it.


@router.post("/auth/login", response_model=AuthOut)
def login(body: LoginIn, session: SessionDep, response: Response) -> dict:
    username = body.username.strip()
    if is_throttled(session, username):
        session.commit()  # persist expired-row cleanup
        raise DomainError(
            429,
            "login_throttled",
            "Too many failed sign-in attempts. Wait a few minutes and try again.",
        )
    user = session.scalar(select(User).where(User.username == body.username.strip()))
    stored = user.password_hash if user is not None else _DUMMY_PASSWORD_HASH
    if user is None or not verify_password(body.password, stored):
        record_failure(session, username)
        record_audit(
            session,
            None,
            actor_username=body.username.strip(),
            action="auth.login_failed",
            entity_type="session",
            summary=f"Failed sign-in attempt for username '{body.username.strip()}'",
        )
        session.commit()
        raise DomainError(401, "invalid_credentials", "Invalid username or password")
    clear_failures(session, username)
    record_audit(
        session,
        user,
        action="auth.login",
        entity_type="session",
        entity_id=user.id,
        summary=f"{user.username} signed in",
    )
    token = issue_token(session, user)
    set_session_cookie(response, token)
    company = session.scalar(select(Company).order_by(Company.id))
    return {
        "token": token,
        "user": user_dict(user, session),
        "company": company_dict(company),
    }


@router.post("/auth/logout", response_model=OkOut)
def logout(
    user: UserDep,
    session: SessionDep,
    response: Response,
    authorization: Annotated[str | None, Header()] = None,
    session_cookie: Annotated[str | None, Cookie(alias=SESSION_COOKIE_NAME)] = None,
) -> dict:
    # Invalidate whichever credential authenticated this request
    # (Bearer header or HttpOnly cookie) and expire the cookie.
    token = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    elif session_cookie:
        token = session_cookie.strip()
    if token:
        row = session.scalar(
            select(SessionToken).where(SessionToken.token_hash == hash_token(token))
        )
        if row is not None:
            session.delete(row)
    clear_session_cookie(response)
    record_audit(
        session,
        user,
        action="auth.logout",
        entity_type="session",
        entity_id=user.id,
        summary=f"{user.username} signed out",
    )
    session.commit()
    return {"ok": True}


@router.get("/auth/me", response_model=MeOut)
def me(
    user: UserDep,
    session: SessionDep,
) -> dict:
    company = session.scalar(select(Company).order_by(Company.id))
    return {"user": user_dict(user, session), "company": company_dict(company)}
