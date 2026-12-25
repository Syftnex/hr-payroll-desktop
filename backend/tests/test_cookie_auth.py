"""HttpOnly cookie session auth + CSRF custom-header defence.

Login/setup set the session token as an HttpOnly SameSite=Strict
cookie (path /api) so the frontend never persists it in web storage.
Auth dependencies accept the cookie OR the Bearer header; a supplied
Bearer header is authoritative. Cookie-authenticated mutations must
send the X-HRPayroll-Request custom header (CSRF defence on top of
SameSite=Strict); Bearer mutations need no such header because the
credential is not ambient.
"""

CSRF = {"X-HRPayroll-Request": "1"}
COOKIE = "hrpayroll_session"


def _setup(client):
    response = client.post(
        "/api/setup",
        json={
            "admin_name": "Admin",
            "username": "admin",
            "password": "password123",
            "company_name": "Acme",
            "data_dir_confirmed": True,
        },
    )
    assert response.status_code == 201, response.text
    return response


def _login(client):
    response = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "password123"},
    )
    assert response.status_code == 200, response.text
    return response


def test_setup_and_login_set_httponly_strict_cookie(client):
    for response in (_setup(client), _login(client)):
        header = response.headers["set-cookie"]
        assert header.startswith(f"{COOKIE}=")
        assert "HttpOnly" in header
        assert "SameSite=strict" in header
        assert "Path=/api" in header
        assert "Max-Age=604800" in header
        # Loopback plain HTTP: a Secure cookie would be dropped.
        assert "Secure" not in header
        # Cookie value is the same session token returned in the body.
        assert response.cookies[COOKIE] == response.json()["token"]


def test_cookie_only_restores_session_via_auth_me(client):
    _setup(client)
    # No Bearer header at all: the cookie jar alone authenticates.
    me = client.get("/api/auth/me")
    assert me.status_code == 200, me.text
    assert me.json()["user"]["username"] == "admin"
    # Setup status also recognises the cookie (no redaction).
    status = client.get("/api/setup/status")
    assert status.json()["company_name"] == "Acme"
    # Without either credential the session is gone.
    client.cookies.clear()
    assert client.get("/api/auth/me").status_code == 401


def test_cookie_mutation_requires_csrf_header(client):
    _setup(client)
    body = {"date": "2026-12-25", "name": "Winter break"}
    blocked = client.post("/api/holidays", json=body)
    assert blocked.status_code == 403, blocked.text
    assert blocked.json()["code"] == "csrf_failed"
    allowed = client.post("/api/holidays", json=body, headers=CSRF)
    assert allowed.status_code == 201, allowed.text


def test_bearer_mutation_needs_no_csrf_header(client, auth):
    client.cookies.clear()
    body = {"date": "2026-12-26", "name": "Boxing day"}
    created = client.post("/api/holidays", json=body, headers=auth)
    assert created.status_code == 201, created.text


def test_invalid_bearer_is_authoritative_over_valid_cookie(client):
    _setup(client)
    response = client.get(
        "/api/auth/me", headers={"Authorization": "Bearer not-a-real-token"}
    )
    assert response.status_code == 401


def test_logout_clears_cookie_and_invalidates_session(client):
    _setup(client)
    token = client.cookies[COOKIE]
    # Cookie-only logout is a mutation: CSRF header required first.
    assert client.post("/api/auth/logout").status_code == 403
    assert client.get("/api/auth/me").status_code == 200

    response = client.post("/api/auth/logout", headers=CSRF)
    assert response.status_code == 200, response.text
    header = response.headers["set-cookie"]
    assert header.startswith(f"{COOKIE}=")
    assert "Max-Age=0" in header
    assert "HttpOnly" in header
    assert "SameSite=strict" in header
    assert "Path=/api" in header

    # The server-side session row is gone: replaying the old cookie
    # (or the same token as Bearer) no longer authenticates.
    client.cookies.set(COOKIE, token, path="/api")
    assert client.get("/api/auth/me").status_code == 401
    client.cookies.clear()
    replay = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert replay.status_code == 401
