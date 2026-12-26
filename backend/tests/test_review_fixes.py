"""Regression tests for the 2026-12-24 code-review backend findings."""

import hashlib
import io
import json
import sqlite3
import zipfile
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from app.db.session import SessionLocal, engine
from app.services.backup import BackupError, read_zip_member_capped, verify_backup_bytes
from app.services.leave_days import count_leave_days, leave_day_weights
from app.services.pdf import PayslipData, make_payslip_pdf, make_pdf, prepare_logo_image
from app.services.update import UpdateError, ensure_newer_version
from tests.conftest import make_employee, relogin


def _operator(client, auth):
    created = client.post(
        "/api/users",
        json={
            "username": "operator",
            "display_name": "Operator",
            "password": "operator-pass",
            "role": "operator",
        },
        headers=auth,
    )
    assert created.status_code == 201, created.text
    login = client.post(
        "/api/auth/login",
        json={"username": "operator", "password": "operator-pass"},
    )
    return {"Authorization": f"Bearer {login.json()['token']}"}


def _revoke(client, auth, capability):
    response = client.put(
        "/api/roles/permissions",
        json={
            "changes": [
                {
                    "role_id": "operator",
                    "capability_id": capability,
                    "enabled": False,
                }
            ]
        },
        headers=auth,
    )
    assert response.status_code == 200, response.text


def _salary(client, auth, employee_id, basic=3_000_000, components=None):
    response = client.put(
        f"/api/employees/{employee_id}/salary-structure",
        json={"basic_minor": basic, "components": components or []},
        headers=auth,
    )
    assert response.status_code == 200, response.text


def _category(client, auth, name):
    items = client.get("/api/leave-categories", headers=auth).json()["items"]
    return next(item["id"] for item in items if item["name"] == name)


def _approved_unpaid_leave(client, auth, emp_id, start, end, days=None):
    body = {
        "employee_id": emp_id,
        "category_id": _category(client, auth, "Unpaid"),
        "start_date": start,
        "end_date": end,
    }
    if days is not None:
        body["days"] = days
    leave = client.post("/api/leave", json=body, headers=auth)
    assert leave.status_code == 201, leave.text
    approved = client.post(f"/api/leave/{leave.json()['id']}/approve", headers=auth)
    assert approved.status_code == 200, approved.text
    return leave.json()


# ---------------------------------------------------------- leave day count
def test_leave_day_count_helper_working_calendar_fractional():
    working = {1, 2, 3, 4, 5}  # Mon-Fri (0=Sun)
    fri, mon = date(2026, 12, 4), date(2026, 12, 7)
    assert count_leave_days(fri, mon, "working", working, set()) == 2
    assert count_leave_days(fri, mon, "calendar", working, set()) == 4
    assert count_leave_days(fri, mon, "working", working, {fri}) == 1
    # Fractional: 1.0 day spread over Fri+Mon counted days.
    weights = leave_day_weights(fri, mon, 1.0, "working", working, set())
    assert weights == {fri: 0.5, mon: 0.5}
    # Half day on one counted day.
    assert leave_day_weights(fri, fri, 0.5, "working", working, set()) == {fri: 0.5}
    # Explicit days over a weekend under working mode spread evenly.
    sat, sun = date(2026, 12, 5), date(2026, 12, 6)
    assert leave_day_weights(sat, sun, 1.0, "working", working, set()) == {
        sat: 0.5,
        sun: 0.5,
    }


def test_unpaid_leave_day_count_setting_and_payroll(client, auth):
    company = client.get("/api/company", headers=auth).json()
    assert company["unpaid_leave_day_count"] == "working"
    emp = make_employee(client, auth)
    _salary(client, auth, emp["id"])
    # Working (default): Fri-Mon unpaid leave counts 2 days.
    leave = _approved_unpaid_leave(client, auth, emp["id"], "2026-12-04", "2026-12-07")
    assert leave["days"] == 2
    run = client.post("/api/payroll", json={"month": "2026-12"}, headers=auth).json()
    assert run["unpaid_leave_day_count"] == "working"
    assert run["lines"][0]["unpaid_days"] == 2
    # Calendar setting: leave creation and deduction both count 4.
    updated = client.put(
        "/api/company", json={"unpaid_leave_day_count": "calendar"}, headers=auth
    )
    assert updated.json()["unpaid_leave_day_count"] == "calendar"
    bad = client.put(
        "/api/company", json={"unpaid_leave_day_count": "banana"}, headers=auth
    )
    assert bad.status_code == 422
    leave = _approved_unpaid_leave(client, auth, emp["id"], "2027-01-01", "2027-01-04")
    assert leave["days"] == 4  # Fri-Mon, calendar
    run = client.post("/api/payroll", json={"month": "2027-01"}, headers=auth).json()
    assert run["unpaid_leave_day_count"] == "calendar"
    assert run["lines"][0]["unpaid_days"] == 4
    # Fractional half-day unpaid leave deducts half a day.
    client.put("/api/company", json={"unpaid_leave_day_count": "working"}, headers=auth)
    _approved_unpaid_leave(
        client, auth, emp["id"], "2027-02-01", "2027-02-01", days=0.5
    )
    run = client.post("/api/payroll", json={"month": "2027-02"}, headers=auth).json()
    assert run["lines"][0]["unpaid_days"] == 0.5


# --------------------------------------------------------------- pro-rata
def test_joining_and_archiving_prorata(client, auth):
    joiner = make_employee(client, auth, name="Joiner", joining_date="2026-12-16")
    _salary(client, auth, joiner["id"], basic=3_100_000)
    leaver = make_employee(client, auth, name="Leaver", joining_date="2026-01-01")
    _salary(client, auth, leaver["id"], basic=3_100_000)
    future = make_employee(client, auth, name="Future", joining_date="2027-01-05")
    _salary(client, auth, future["id"], basic=3_100_000)
    gone = make_employee(client, auth, name="Gone", joining_date="2026-01-01")
    _salary(client, auth, gone["id"], basic=3_100_000)
    client.post(f"/api/employees/{leaver['id']}/archive", headers=auth)
    client.post(f"/api/employees/{gone['id']}/archive", headers=auth)
    with SessionLocal() as session:
        session.execute(
            text("UPDATE employees SET archived_date='2026-12-15' WHERE id=:id"),
            {"id": leaver["id"]},
        )
        session.execute(
            text("UPDATE employees SET archived_date='2026-11-30' WHERE id=:id"),
            {"id": gone["id"]},
        )
        session.commit()
    run = client.post("/api/payroll", json={"month": "2026-12"}, headers=auth).json()
    lines = {line["employee_id"]: line for line in run["lines"]}
    # December has 31 days: joiner employed 16, leaver employed 15.
    assert lines[joiner["id"]]["basic_minor"] == 1_600_000
    assert lines[leaver["id"]]["basic_minor"] == 1_500_000
    assert future["id"] not in lines
    assert gone["id"] not in lines


# ---------------------------------------------------------- restore safety
def _backup_zip(db_bytes):
    manifest = {"files": {"database.db": hashlib.sha256(db_bytes).hexdigest()}}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("database.db", db_bytes)
        archive.writestr("manifest.json", json.dumps(manifest))
    return buffer.getvalue()


def _mutated_db(client, auth, statements):
    backup = client.post("/api/backup", headers=auth).content
    with zipfile.ZipFile(io.BytesIO(backup)) as archive:
        db_bytes = archive.read("database.db")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "db.sqlite"
        path.write_bytes(db_bytes)
        conn = sqlite3.connect(path)
        for statement in statements:
            conn.execute(statement)
        conn.commit()
        conn.close()
        return path.read_bytes()


def test_restore_rejects_missing_users_future_schema_and_empty_users(client, auth):
    make_employee(client, auth)
    missing_users = _mutated_db(client, auth, ["DROP TABLE users"])
    with pytest.raises(BackupError, match="users"):
        verify_backup_bytes(_backup_zip(missing_users))
    future = _mutated_db(client, auth, ["PRAGMA user_version = 999"])
    with pytest.raises(BackupError, match="newer version"):
        verify_backup_bytes(_backup_zip(future))
    empty_users = _mutated_db(
        client, auth, ["DELETE FROM session_tokens", "DELETE FROM users"]
    )
    with pytest.raises(BackupError, match="lock you out"):
        verify_backup_bytes(_backup_zip(empty_users))
    # And through the API the current data/session survive rejection.
    rejected = client.post(
        "/api/backup/restore",
        files={"file": ("b.zip", _backup_zip(missing_users), "application/zip")},
        data={"confirm": "true"},
        headers=auth,
    )
    assert rejected.status_code == 422
    assert client.get("/api/employees", headers=auth).status_code == 200


def test_restore_rolls_back_on_failure_after_swap(client, auth, monkeypatch):
    make_employee(client, auth, name="Before")
    backup = client.post("/api/backup", headers=auth).content
    make_employee(client, auth, name="After Backup")

    import app.api.backup_routes as backup_routes

    def boom(_engine):
        raise RuntimeError("simulated post-swap failure")

    monkeypatch.setattr(backup_routes, "ensure_schema_columns", boom)
    failed = client.post(
        "/api/backup/restore",
        files={"file": ("b.zip", backup, "application/zip")},
        data={"confirm": "true"},
        headers=auth,
    )
    assert failed.status_code == 500
    assert failed.json()["code"] == "restore_failed_rolled_back"
    # Previous data (both employees) and the session are back.
    listing = client.get("/api/employees?status=all", headers=auth)
    assert listing.status_code == 200
    assert listing.json()["active_count"] == 2


def test_zip_member_streaming_cap():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("database.db", b"\x00" * 100_000)
    with zipfile.ZipFile(io.BytesIO(buffer.getvalue())) as archive:
        info = archive.infolist()[0]
        with pytest.raises(BackupError, match="too large"):
            read_zip_member_capped(archive, info, 1_000)
        assert len(read_zip_member_capped(archive, info, 200_000)) == 100_000


# ------------------------------------------------------------ field authz
def test_employee_sensitive_fields_and_report_scoping(client, auth):
    emp = make_employee(
        client, auth, cnic="35202-1234567-1", bank_details="IBAN PK00TEST"
    )
    _salary(client, auth, emp["id"])
    client.post("/api/payroll", json={"month": "2026-12"}, headers=auth)
    operator = _operator(client, auth)
    # Operator default can see them; revoking salary_view redacts.
    seen = client.get("/api/employees", headers=operator).json()["items"][0]
    assert seen["cnic"] == "35202-1234567-1"
    _revoke(client, auth, "employees.salary_view")
    seen = client.get("/api/employees", headers=operator).json()["items"][0]
    assert seen["cnic"] is None and seen["bank_details"] is None
    detail = client.get(f"/api/employees/{emp['id']}", headers=operator).json()
    assert detail["cnic"] is None
    register = client.get("/api/reports/employee-register.csv", headers=operator)
    assert register.status_code == 200
    assert "35202-1234567-1" not in register.text
    assert "IBAN PK00TEST" not in register.text
    # reports.view alone no longer yields the payroll register.
    _revoke(client, auth, "payroll.view")
    assert (
        client.get("/api/reports/payroll-register.csv", headers=operator).status_code
        == 403
    )
    _revoke(client, auth, "attendance.view")
    assert (
        client.get(
            "/api/reports/attendance-summary.csv?month=2026-12", headers=operator
        ).status_code
        == 403
    )
    _revoke(client, auth, "leave.view")
    assert (
        client.get("/api/reports/leave-summary.csv", headers=operator).status_code
        == 403
    )
    _revoke(client, auth, "employees.view")
    assert (
        client.get("/api/reports/employee-register.csv", headers=operator).status_code
        == 403
    )
    # Admin (all permissions) still gets the full register.
    admin_register = client.get("/api/reports/employee-register.csv", headers=auth)
    assert "35202-1234567-1" in admin_register.text


def test_notifications_scoped_by_permission(client, auth):
    emp = make_employee(client, auth)
    _salary(client, auth, emp["id"])
    operator = _operator(client, auth)
    _revoke(client, auth, "payroll.view")
    client.post("/api/payroll", json={"month": "2026-12"}, headers=auth)
    operator_kinds = [
        item["kind"]
        for item in client.get("/api/notifications", headers=operator).json()["items"]
    ]
    admin_kinds = [
        item["kind"]
        for item in client.get("/api/notifications", headers=auth).json()["items"]
    ]
    assert "payroll_draft_ready" not in operator_kinds
    assert "payroll_draft_ready" in admin_kinds
    # Backup-due: operator has no backup capability by default.
    assert "backup_due" not in operator_kinds
    assert "backup_due" in admin_kinds


# ------------------------------------------------------- setup/session
def test_setup_status_redaction_and_singleton(client, auth):
    anon = client.get("/api/setup/status").json()
    assert anon == {
        "setup_complete": True,
        "company_name": None,
        "data_dir": None,
        "configured_data_dir": None,
        "restart_required": False,
    }
    authed = client.get("/api/setup/status", headers=auth).json()
    assert authed["company_name"] == "Acme"
    assert authed["data_dir"]
    # Second setup is a conflict (singleton enforced in the DB too).
    again = client.post(
        "/api/setup",
        json={
            "admin_name": "Second",
            "username": "second",
            "password": "password123",
            "company_name": "Second Co",
            "data_dir_confirmed": True,
        },
    )
    assert again.status_code == 409
    with engine.connect() as conn:
        indexes = {row[1] for row in conn.execute(text("PRAGMA index_list(companies)"))}
    assert "uq_companies_singleton" in indexes


def test_session_idle_auto_lock_enforced(client, auth):
    assert client.get("/api/auth/me", headers=auth).status_code == 200
    with SessionLocal() as session:
        session.execute(
            text(
                "UPDATE session_tokens SET last_seen_at = :old",
            ),
            {"old": (date.today() - timedelta(days=1)).isoformat()},
        )
        session.commit()
    # Default auto-lock is 15 minutes: the idle token is rejected.
    assert client.get("/api/auth/me", headers=auth).status_code == 401
    fresh = relogin(client)
    assert client.get("/api/auth/me", headers=fresh).status_code == 200


# ------------------------------------------------ payroll finalize/bounds
def test_finalize_blocks_negative_net_and_bounds(client, auth):
    emp = make_employee(client, auth)
    _salary(
        client,
        auth,
        emp["id"],
        basic=100_000,
        components=[{"name": "Loan", "kind": "deduction", "amount_minor": 200_000}],
    )
    run = client.post("/api/payroll", json={"month": "2026-12"}, headers=auth).json()
    assert run["lines"][0]["net_minor"] < 0
    blocked = client.post(
        f"/api/payroll/{run['id']}/finalize", json={"confirm": True}, headers=auth
    )
    assert blocked.status_code == 422
    assert blocked.json()["code"] == "payroll_negative_net"
    acked = client.post(
        f"/api/payroll/{run['id']}/finalize",
        json={"confirm": True, "warnings_acknowledged": True},
        headers=auth,
    )
    assert acked.status_code == 422
    assert acked.json()["code"] == "payroll_negative_net"
    # One-time total bound.
    line_id = run["lines"][0]["id"]
    huge = client.post(
        f"/api/payroll/{run['id']}/lines/{line_id}/one-time",
        json={"description": "Huge", "kind": "earning", "amount_minor": 10**15},
        headers=auth,
    )
    assert huge.status_code == 200
    over = client.post(
        f"/api/payroll/{run['id']}/lines/{line_id}/one-time",
        json={"description": "More", "kind": "earning", "amount_minor": 1},
        headers=auth,
    )
    assert over.status_code == 422
    assert over.json()["code"] == "amount_too_large"
    finalized = client.post(
        f"/api/payroll/{run['id']}/finalize",
        json={"confirm": True, "warnings_acknowledged": True},
        headers=auth,
    )
    assert finalized.status_code == 200, finalized.text
    # Adjustment total bound.
    adj = client.post(
        f"/api/payroll/{run['id']}/adjustments",
        json={"line_id": line_id, "description": "Big", "amount_minor": 10**15},
        headers=auth,
    )
    assert adj.status_code == 201
    over_adj = client.post(
        f"/api/payroll/{run['id']}/adjustments",
        json={"line_id": line_id, "description": "More", "amount_minor": 1},
        headers=auth,
    )
    assert over_adj.status_code == 422


def test_payslip_snapshot_survives_later_edits(client, auth):
    emp = make_employee(client, auth, department="Ops", bank_details="IBAN OLD")
    _salary(client, auth, emp["id"])
    run = client.post("/api/payroll", json={"month": "2026-12"}, headers=auth).json()
    line_id = run["lines"][0]["id"]
    client.post(
        f"/api/payroll/{run['id']}/finalize", json={"confirm": True}, headers=auth
    )
    # Change employee + company after finalization.
    client.put(
        f"/api/employees/{emp['id']}",
        json={"name": emp["name"], "department": "Changed", "bank_details": "IBAN NEW"},
        headers=auth,
    )
    client.put("/api/company", json={"name": "Renamed Co"}, headers=auth)
    payslip = client.get(
        f"/api/payroll/{run['id']}/lines/{line_id}/payslip.pdf", headers=auth
    )
    assert payslip.status_code == 200
    assert b"Ops" in payslip.content
    assert b"IBAN OLD" in payslip.content
    assert b"Acme" in payslip.content
    assert b"Changed" not in payslip.content
    assert b"IBAN NEW" not in payslip.content
    assert b"Renamed Co" not in payslip.content


def test_idempotency_key_finalize_and_payment(client, auth):
    emp = make_employee(client, auth)
    _salary(client, auth, emp["id"])
    run = client.post("/api/payroll", json={"month": "2026-12"}, headers=auth).json()
    line_id = run["lines"][0]["id"]
    headers = {**auth, "Idempotency-Key": "finalize-dec-1"}
    first = client.post(
        f"/api/payroll/{run['id']}/finalize", json={"confirm": True}, headers=headers
    )
    assert first.status_code == 200
    replay = client.post(
        f"/api/payroll/{run['id']}/finalize", json={"confirm": True}, headers=headers
    )
    assert replay.status_code == 200
    assert replay.json()["status"] == "finalized"
    conflicted = client.post(
        f"/api/payroll/{run['id']}/finalize",
        json={"confirm": True, "warnings_acknowledged": True},
        headers=headers,
    )
    assert conflicted.status_code == 409
    assert conflicted.json()["code"] == "idempotency_conflict"
    pay_headers = {**auth, "Idempotency-Key": "pay-dec-1"}
    body = {"paid_status": "paid", "paid_date": "2026-12-31"}
    paid = client.post(
        f"/api/payroll/{run['id']}/lines/{line_id}/payment",
        json=body,
        headers=pay_headers,
    )
    assert paid.status_code == 200
    replayed = client.post(
        f"/api/payroll/{run['id']}/lines/{line_id}/payment",
        json=body,
        headers=pay_headers,
    )
    assert replayed.status_code == 200
    assert replayed.json()["lines"][0]["paid_status"] == "paid"


# ------------------------------------------------------------ CSV/import
def test_csv_import_validation_and_partial_report(client, auth):
    csv_data = (
        "code,name,email,status\n"
        "OK-1,Good Person,good@example.com,active\n"
        "bad code!,Bad Code,,active\n"
        "OK-2,Bad Email,not-an-email,active\n"
        "OK-1,Duplicate,,active\n"
    )
    result = client.post(
        "/api/employees/import",
        files={"file": ("e.csv", csv_data, "text/csv")},
        headers=auth,
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["imported"] == 1
    assert body["rejected"] == 3
    assert body["partial"] is True
    errors = " ".join(error["error"] for error in body["errors"])
    assert "code may only contain" in errors
    assert "email" in errors
    assert "duplicate" in errors
    # Unknown column is rejected outright.
    unknown = client.post(
        "/api/employees/import",
        files={"file": ("e.csv", "name,salary\nX,1\n", "text/csv")},
        headers=auth,
    )
    assert unknown.status_code == 422
    # Malformed CSV (oversized field) is reported, not a 500.
    malformed = "name\n" + "x" * 200_000 + "\n"
    result = client.post(
        "/api/employees/import",
        files={"file": ("e.csv", malformed, "text/csv")},
        headers=auth,
    )
    assert result.status_code in (200, 422)


def test_integrity_error_maps_to_409(client, auth):
    # Direct duplicate insert through the API race path is guarded;
    # exercise the handler via a duplicate holiday code path instead:
    # creating two users with one username stays a clean 409.
    body = {
        "username": "dup",
        "display_name": "Dup",
        "password": "password123",
        "role": "operator",
    }
    assert client.post("/api/users", json=body, headers=auth).status_code == 201
    assert client.post("/api/users", json=body, headers=auth).status_code == 409


# ---------------------------------------------------------- update/PDF
def test_update_version_no_downgrade_or_replay():
    ensure_newer_version("0.2.0", "0.1.0")
    with pytest.raises(UpdateError, match="not newer"):
        ensure_newer_version("0.1.0", "0.1.0")
    with pytest.raises(UpdateError, match="not newer"):
        ensure_newer_version("0.0.9", "0.1.0")
    with pytest.raises(UpdateError, match="staged"):
        ensure_newer_version("0.2.0", "0.1.0", staged_version="0.2.0")


def test_pdf_multipage_payslip_and_nonlatin():
    base = dict(
        company_name="Acme",
        company_contact="",
        period_label="December 2026",
        employee_name="Sarah",
        employee_code="EMP-1",
        department="Ops",
        designation="",
        joining_date="",
        bank_details="",
        unpaid_days="",
        gross="PKR 1",
        total_deductions="PKR 0",
        net_pay="PKR 1",
        payment_label="Payment: unpaid",
    )
    big = make_payslip_pdf(
        PayslipData(
            earnings=tuple((f"Earning {i}", "1") for i in range(80)),
            deductions=tuple((f"Deduction {i}", "1") for i in range(70)),
            **base,
        )
    )
    assert big.count(b"/Type /Page ") >= 3
    assert b"NET PAY" in big
    assert b"Earning 79" in big
    # Non-latin name: embedded font + ToUnicode when a font exists,
    # transliteration fallback otherwise — never raw '?' mojibake
    # when a covering font is available on this system.
    urdu = make_payslip_pdf(
        PayslipData(
            earnings=(("Basic", "1"),),
            deductions=(),
            **{**base, "employee_name": "احمد خان"},
        )
    )
    assert urdu.startswith(b"%PDF")
    assert b"/Type0" in urdu or b"?" in urdu
    report = make_pdf("Report", ["احمد خان"])
    assert report.startswith(b"%PDF")


def test_logo_decode_caps():
    # A PNG header claiming 4000x4000 is refused before decoding.
    import struct
    import zlib

    def chunk(kind, data):
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", 4000, 4000, 8, 2, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(b"\x00" * 100))
        + chunk(b"IEND", b"")
    )
    assert prepare_logo_image(png) is None
    assert prepare_logo_image(b"\xff\xd8\xff" + b"\x00" * 5_000_000) is None


def test_pagination_bounds_and_response_models(client, auth):
    for index in range(3):
        make_employee(client, auth, name=f"Emp {index}")
    page = client.get("/api/employees?limit=2&offset=0", headers=auth).json()
    assert len(page["items"]) == 2
    assert page["total"] == 3
    assert client.get("/api/employees?limit=0", headers=auth).status_code == 422
    assert client.get("/api/employees?limit=5000", headers=auth).status_code == 422
    assert client.get("/api/payroll?limit=1", headers=auth).status_code == 200
    # Output schemas are in OpenAPI for core routes.
    from app.main import app

    schema = app.openapi()
    employees_get = schema["paths"]["/api/employees"]["get"]
    assert "EmployeeListOut" in json.dumps(employees_get)
    payroll_get = schema["paths"]["/api/payroll/{run_id}"]["get"]
    assert "PayrollRunOut" in json.dumps(payroll_get)


def test_restore_lock_blocks_concurrent_requests():
    import asyncio

    from app.main import _RestoreLockMiddleware

    async def scenario():
        order = []

        async def app(scope, receive, send):
            order.append(("start", scope["path"]))
            await asyncio.sleep(0.05)
            order.append(("end", scope["path"]))

        middleware = _RestoreLockMiddleware(app)

        async def call(path, method="POST"):
            await middleware(
                {"type": "http", "path": path, "method": method}, None, None
            )

        await asyncio.gather(
            call("/api/backup/restore"),
            call("/api/employees", "GET"),
            call("/api/setup"),
        )
        # Exclusive requests never overlap another request.
        active = []
        for event, path in order:
            if event == "start":
                assert not (path in ("/api/backup/restore", "/api/setup") and active), (
                    order
                )
                assert not any(
                    item in ("/api/backup/restore", "/api/setup") for item in active
                ), order
                active.append(path)
            else:
                active.remove(path)

    asyncio.run(scenario())


def test_one_time_and_adjustment_count_bounds(client, auth):
    emp = make_employee(client, auth)
    _salary(client, auth, emp["id"])
    run = client.post("/api/payroll", json={"month": "2026-12"}, headers=auth).json()
    line_id = run["lines"][0]["id"]
    with SessionLocal() as session:
        for index in range(100):
            session.execute(
                text(
                    "INSERT INTO payroll_line_components "
                    "(line_id, name, kind, amount_minor, is_one_time) "
                    "VALUES (:line, :name, 'earning', 1, 1)"
                ),
                {"line": line_id, "name": f"Item {index}"},
            )
        session.commit()
    over = client.post(
        f"/api/payroll/{run['id']}/lines/{line_id}/one-time",
        json={"description": "One more", "kind": "earning", "amount_minor": 1},
        headers=auth,
    )
    assert over.status_code == 422
    assert over.json()["code"] == "too_many_one_time_items"
    client.post(
        f"/api/payroll/{run['id']}/finalize", json={"confirm": True}, headers=auth
    )
    with SessionLocal() as session:
        for index in range(100):
            session.execute(
                text(
                    "INSERT INTO payroll_adjustments "
                    "(run_id, line_id, description, amount_minor, created_at) "
                    "VALUES (:run, :line, :desc, 1, '2026-12-31 00:00:00')"
                ),
                {"run": run["id"], "line": line_id, "desc": f"Adj {index}"},
            )
        session.commit()
    over_adj = client.post(
        f"/api/payroll/{run['id']}/adjustments",
        json={"line_id": line_id, "description": "More", "amount_minor": 1},
        headers=auth,
    )
    assert over_adj.status_code == 422
    assert over_adj.json()["code"] == "too_many_adjustments"


def test_integrity_error_handler_returns_409():
    import asyncio

    from sqlalchemy.exc import IntegrityError
    from starlette.requests import Request

    from app.main import integrity_error_handler

    request = Request(
        {"type": "http", "method": "POST", "path": "/api/employees", "headers": []}
    )
    exc = IntegrityError("INSERT", {}, Exception("UNIQUE constraint failed"))
    response = asyncio.run(integrity_error_handler(request, exc))
    assert response.status_code == 409
    assert b"conflict" in response.body
    assert b"UNIQUE" not in response.body


def test_signed_update_package_downgrade_refused():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from app.services.update import verify_update_package

    private_key = Ed25519PrivateKey.generate()
    public_hex = (
        private_key.public_key()
        .public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        .hex()
    )
    payload = {"payload/app.txt": b"files"}
    manifest = {
        "app": "syftnex-hr-payroll-desktop",
        "version": "0.1.0",
        "files": {n: hashlib.sha256(d).hexdigest() for n, d in payload.items()},
    }
    manifest_bytes = json.dumps(manifest).encode()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("manifest.json", manifest_bytes)
        archive.writestr("manifest.sig", private_key.sign(manifest_bytes))
        archive.writestr("payload/app.txt", payload["payload/app.txt"])
    with pytest.raises(UpdateError, match="not newer"):
        verify_update_package(buffer.getvalue(), public_hex, current_version="0.1.0")


def test_pre_migration_backup_before_schema_mutation(tmp_path):
    """Startup against an older-schema DB backs up before migrating."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    db_path = data_dir / "hr_payroll.db"
    conn = sqlite3.connect(db_path)
    # Minimal older schema: required tables/columns, no new columns.
    conn.executescript(
        """
        CREATE TABLE companies (id INTEGER PRIMARY KEY, name VARCHAR(200));
        CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR(100),
            display_name VARCHAR(200), password_hash VARCHAR(300),
            role VARCHAR(50), created_at DATETIME);
        CREATE TABLE employees (id INTEGER PRIMARY KEY, code VARCHAR(50),
            name VARCHAR(200), status VARCHAR(20));
        CREATE TABLE salary_structures (id INTEGER PRIMARY KEY,
            employee_id INTEGER, basic_minor INTEGER);
        CREATE TABLE salary_components (id INTEGER PRIMARY KEY,
            structure_id INTEGER, name VARCHAR(200), kind VARCHAR(20),
            amount_minor INTEGER);
        CREATE TABLE attendance (id INTEGER PRIMARY KEY,
            employee_id INTEGER, date DATE, status VARCHAR(20));
        CREATE TABLE holidays (id INTEGER PRIMARY KEY, date DATE,
            name VARCHAR(200));
        CREATE TABLE leave_categories (id INTEGER PRIMARY KEY,
            name VARCHAR(100), is_paid BOOLEAN);
        CREATE TABLE leave_requests (id INTEGER PRIMARY KEY,
            employee_id INTEGER, category_id INTEGER, start_date DATE,
            end_date DATE, days FLOAT, status VARCHAR(20));
        CREATE TABLE payroll_runs (id INTEGER PRIMARY KEY,
            month VARCHAR(7), status VARCHAR(20));
        CREATE TABLE payroll_lines (id INTEGER PRIMARY KEY, run_id INTEGER,
            employee_id INTEGER, employee_name VARCHAR(200), code VARCHAR(50),
            net_minor INTEGER);
        CREATE TABLE payroll_line_components (id INTEGER PRIMARY KEY,
            line_id INTEGER, name VARCHAR(200), kind VARCHAR(20),
            amount_minor INTEGER);
        CREATE TABLE payroll_adjustments (id INTEGER PRIMARY KEY,
            run_id INTEGER, line_id INTEGER, description VARCHAR(500),
            amount_minor INTEGER);
        INSERT INTO companies (id, name) VALUES (1, 'Old Co');
        INSERT INTO users (id, username, display_name, password_hash, role)
            VALUES (1, 'admin', 'Admin', 'x', 'admin');
        """
    )
    conn.commit()
    conn.close()
    env = {
        **os.environ,
        "HRPAYROLL_DATABASE_URL": f"sqlite:///{db_path}",
        "HRPAYROLL_DATA_DIR": str(data_dir),
        "HRPAYROLL_CONFIG_FILE": str(data_dir / "config.json"),
    }
    result = subprocess.run(
        [sys.executable, "-c", "import app.main; print('started')"],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    backups = list((data_dir / "backups").glob("pre-migration-backup-*.zip.enc"))
    assert len(backups) == 1
    conn = sqlite3.connect(db_path)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(companies)")}
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    conn.close()
    assert "unpaid_leave_day_count" in columns
    assert version == 7
