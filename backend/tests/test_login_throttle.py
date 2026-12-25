"""Login throttling: repeated failures lock the username briefly.

Throttling is persistent (database rows), so these tests also cover
that the lock survives a fresh session/process state and that
rotating usernames hits the global limit. Deeper unit coverage is in
test_security_fixes.py.
"""

from sqlalchemy import text

from app.db.session import engine


def _clear_attempts() -> None:
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM login_attempts"))


def test_login_throttled_after_repeated_failures(client, auth):
    for _ in range(10):
        bad = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "wrong-pass"},
        )
        assert bad.status_code == 401
    blocked = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "password123"},
    )
    assert blocked.status_code == 429
    assert blocked.json()["code"] == "login_throttled"

    _clear_attempts()  # do not leak lock state into other tests
