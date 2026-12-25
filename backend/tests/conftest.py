import os
import shutil
import tempfile
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="hrpayroll-tests-")
os.environ["HRPAYROLL_DATABASE_URL"] = f"sqlite:///{_TMP}/test.db"
os.environ["HRPAYROLL_DATA_DIR"] = _TMP
os.environ["HRPAYROLL_CONFIG_FILE"] = f"{_TMP}/desktop-config.json"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db.session import Base, engine  # noqa: E402
from app.main import app  # noqa: E402

TABLES = [
    "audit_log",
    "role_permissions",
    "notifications",
    "payroll_adjustments",
    "payroll_line_components",
    "payroll_lines",
    "payroll_runs",
    "leave_requests",
    "leave_categories",
    "holidays",
    "attendance_audit",
    "attendance",
    "salary_components",
    "salary_structures",
    "employees",
    "session_tokens",
    "users",
    "companies",
    "app_meta",
    "idempotency_keys",
    "login_attempts",
]


@pytest.fixture()
def client():
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("PRAGMA foreign_keys=OFF"))
        for table in TABLES:
            conn.execute(text(f"DELETE FROM {table}"))
        conn.execute(text("PRAGMA foreign_keys=ON"))
    # Uploaded files / backups from a previous test must not leak in.
    for name in ("files", "backups", "updates"):
        shutil.rmtree(Path(_TMP) / name, ignore_errors=True)
    Path(_TMP, "desktop-config.json").unlink(missing_ok=True)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def auth(client):
    response = client.post(
        "/api/setup",
        json={
            "admin_name": "Admin",
            "username": "admin",
            "password": "password123",
            "company_name": "Acme",
            "currency": "PKR",
            "timezone": "Asia/Karachi",
            "working_days": [1, 2, 3, 4, 5],
            "data_dir_confirmed": True,
        },
    )
    assert response.status_code == 201, response.text
    # Bearer fixture: drop the HttpOnly session cookie setup set, so
    # headerless calls in tests stay genuinely unauthenticated.
    # Cookie behaviour itself is covered in test_cookie_auth.py.
    client.cookies.clear()
    token = response.json()["token"]
    return {"Authorization": f"Bearer {token}"}


def make_employee(client, auth, name="Sarah Khan", **extra):
    response = client.post("/api/employees", json={"name": name, **extra}, headers=auth)
    assert response.status_code == 201, response.text
    return response.json()


def relogin(client):
    """Fresh admin headers (e.g. after restore invalidates sessions)."""
    response = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "password123"},
    )
    assert response.status_code == 200, response.text
    client.cookies.clear()  # bearer-only, as in the auth fixture
    return {"Authorization": f"Bearer {response.json()['token']}"}
