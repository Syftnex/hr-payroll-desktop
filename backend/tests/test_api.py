import hashlib
import io
import json
import zipfile

from tests.conftest import make_employee


def test_setup_login_and_auth_guard(client):
    assert client.get("/api/setup/status").json()["setup_complete"] is False
    assert client.get("/api/employees").status_code == 401
    setup = client.post(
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
    assert setup.status_code == 201
    assert client.post("/api/setup", json={}).status_code == 422
    again = client.post(
        "/api/setup",
        json={
            "admin_name": "Admin",
            "username": "admin2",
            "password": "password123",
            "company_name": "Other",
            "data_dir_confirmed": True,
        },
    )
    assert again.status_code == 409
    bad = client.post(
        "/api/auth/login", json={"username": "admin", "password": "wrong-pass"}
    )
    assert bad.status_code == 401
    assert bad.json()["code"] == "invalid_credentials"
    login = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "password123"},
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    assert (
        client.get("/api/auth/me", headers=headers).json()["user"]["username"]
        == "admin"
    )
    assert client.post("/api/auth/logout", headers=headers).json() == {"ok": True}
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_employee_limit_archive_restore(client, auth):
    employees = [make_employee(client, auth, name=f"Emp {i}") for i in range(10)]
    blocked = client.post("/api/employees", json={"name": "Eleventh"}, headers=auth)
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "employee_limit_reached"
    client.post(f"/api/employees/{employees[0]['id']}/archive", headers=auth)
    eleventh = make_employee(client, auth, name="Eleventh")
    restore = client.post(f"/api/employees/{employees[0]['id']}/restore", headers=auth)
    assert restore.status_code == 409
    listing = client.get("/api/employees?status=all", headers=auth).json()
    assert listing["active_count"] == 10
    assert listing["limit"] == 10
    assert eleventh["code"] not in {e["code"] for e in employees}


def test_employee_csv_export_import(client, auth):
    make_employee(client, auth, name="Sarah Khan", department="Ops")
    exported = client.get("/api/employees/export.csv", headers=auth)
    assert exported.status_code == 200
    assert "Sarah Khan" in exported.text
    csv_data = (
        "code,name,department,status\n"
        "IMP-1,Tom Ali,Ops,active\n"
        "IMP-1,Duplicate Code,Ops,active\n"
        ",,Ops,active\n"
    )
    result = client.post(
        "/api/employees/import",
        files={"file": ("employees.csv", csv_data, "text/csv")},
        headers=auth,
    )
    assert result.status_code == 200
    assert result.json()["imported"] == 1
    assert len(result.json()["errors"]) == 2


def test_attendance_upsert_duplicate_and_audit(client, auth):
    emp = make_employee(client, auth)
    payload = {
        "date": "2026-12-01",
        "entries": [{"employee_id": emp["id"], "status": "present"}],
    }
    assert (
        client.post("/api/attendance/bulk", json=payload, headers=auth).status_code
        == 200
    )
    payload["entries"][0] = {
        "employee_id": emp["id"],
        "status": "absent",
        "reason": "correction",
    }
    assert (
        client.post("/api/attendance/bulk", json=payload, headers=auth).status_code
        == 200
    )
    day = client.get("/api/attendance?date=2026-12-01", headers=auth).json()
    assert len(day["items"]) == 1
    assert day["items"][0]["status"] == "absent"
    audit = client.get(
        f"/api/attendance/audit?employee_id={emp['id']}", headers=auth
    ).json()["items"]
    assert len(audit) == 1
    assert audit[0]["old_status"] == "present"
    assert audit[0]["new_status"] == "absent"
    assert audit[0]["reason"] == "correction"
    monthly = client.get("/api/attendance/monthly?month=2026-12", headers=auth).json()[
        "items"
    ]
    assert monthly[0]["absent"] == 1


def _category_id(client, auth, name):
    items = client.get("/api/leave-categories", headers=auth).json()["items"]
    return next(c["id"] for c in items if c["name"] == name)


def test_leave_overlap_and_summary(client, auth):
    emp = make_employee(client, auth)
    annual = _category_id(client, auth, "Annual")
    first = client.post(
        "/api/leave",
        json={
            "employee_id": emp["id"],
            "category_id": annual,
            "start_date": "2026-12-07",
            "end_date": "2026-12-09",
        },
        headers=auth,
    )
    assert first.status_code == 201
    overlap = client.post(
        "/api/leave",
        json={
            "employee_id": emp["id"],
            "category_id": annual,
            "start_date": "2026-12-09",
            "end_date": "2026-12-11",
        },
        headers=auth,
    )
    assert overlap.status_code == 409
    assert overlap.json()["code"] == "leave_overlap"
    approved = client.post(f"/api/leave/{first.json()['id']}/approve", headers=auth)
    assert approved.json()["status"] == "approved"
    assert (
        client.post(f"/api/leave/{first.json()['id']}/reject", headers=auth).status_code
        == 409
    )
    summary = client.get("/api/leave/summary", headers=auth).json()["items"]
    assert summary[0]["days"] == 3


def _payroll_setup(client, auth):
    emp = make_employee(client, auth)
    client.put(
        f"/api/employees/{emp['id']}/salary-structure",
        json={
            "basic_minor": 3_000_000,
            "components": [
                {"name": "Transport", "kind": "earning", "amount_minor": 200_000}
            ],
        },
        headers=auth,
    )
    client.post(
        "/api/attendance/bulk",
        json={
            "date": "2026-12-01",
            "entries": [{"employee_id": emp["id"], "status": "absent"}],
        },
        headers=auth,
    )
    client.post(
        "/api/attendance/bulk",
        json={
            "date": "2026-12-02",
            "entries": [{"employee_id": emp["id"], "status": "half_day"}],
        },
        headers=auth,
    )
    return emp


def test_payroll_draft_warnings_finalize_immutable(client, auth):
    emp = _payroll_setup(client, auth)
    make_employee(client, auth, name="No Salary")
    unpaid = _category_id(client, auth, "Unpaid")
    leave = client.post(
        "/api/leave",
        json={
            "employee_id": emp["id"],
            "category_id": unpaid,
            "start_date": "2026-12-03",
            "end_date": "2026-12-03",
        },
        headers=auth,
    ).json()
    run = client.post("/api/payroll", json={"month": "2026-12"}, headers=auth)
    assert run.status_code == 201, run.text
    run = run.json()
    assert any("Missing salary" in w for w in run["warnings"])
    assert any("pending leave" in w for w in run["warnings"])
    duplicate = client.post("/api/payroll", json={"month": "2026-12"}, headers=auth)
    assert duplicate.status_code == 409
    line = next(item for item in run["lines"] if item["employee_id"] == emp["id"])
    # unpaid days: 1 absent + 0.5 half; pending leave not counted yet
    assert line["unpaid_days"] == 1.5
    assert line["gross_minor"] == 3_200_000
    assert line["deductions_minor"] == 150_000
    assert line["net_minor"] == 3_050_000
    # Approve unpaid leave, recompute: +1 unpaid day
    client.post(f"/api/leave/{leave['id']}/approve", headers=auth)
    run = client.post(f"/api/payroll/{run['id']}/recompute", headers=auth).json()
    line = next(item for item in run["lines"] if item["employee_id"] == emp["id"])
    assert line["unpaid_days"] == 2.5
    assert line["net_minor"] == 3_200_000 - 250_000
    # One-time earning
    run = client.post(
        f"/api/payroll/{run['id']}/lines/{line['id']}/one-time",
        json={"description": "Bonus", "kind": "earning", "amount_minor": 50_000},
        headers=auth,
    ).json()
    line = next(item for item in run["lines"] if item["employee_id"] == emp["id"])
    assert line["net_minor"] == 3_000_000
    # Adjustment before finalize is rejected
    early = client.post(
        f"/api/payroll/{run['id']}/adjustments",
        json={"line_id": line["id"], "description": "Fix", "amount_minor": 1},
        headers=auth,
    )
    assert early.status_code == 409
    assert (
        client.post(
            f"/api/payroll/{run['id']}/finalize",
            json={"confirm": False},
            headers=auth,
        ).status_code
        == 422
    )
    # Missing-salary warning blocks finalize until acknowledged.
    blocked = client.post(
        f"/api/payroll/{run['id']}/finalize",
        json={"confirm": True},
        headers=auth,
    )
    assert blocked.status_code == 422
    assert blocked.json()["code"] == "warnings_not_acknowledged"
    run = client.post(
        f"/api/payroll/{run['id']}/finalize",
        json={"confirm": True, "warnings_acknowledged": True},
        headers=auth,
    ).json()
    assert run["status"] == "finalized"
    for url, payload in [
        (f"/api/payroll/{run['id']}/recompute", None),
        (
            f"/api/payroll/{run['id']}/lines/{line['id']}/one-time",
            {"description": "X", "kind": "earning", "amount_minor": 1},
        ),
        (f"/api/payroll/{run['id']}/finalize", {"confirm": True}),
    ]:
        response = client.post(url, json=payload, headers=auth)
        assert response.status_code == 409, url
    adjusted = client.post(
        f"/api/payroll/{run['id']}/adjustments",
        json={
            "line_id": line["id"],
            "description": "Correction",
            "amount_minor": -10_000,
        },
        headers=auth,
    )
    assert adjusted.status_code == 201
    assert adjusted.json()["totals"]["adjustments_minor"] == -10_000
    paid = client.post(
        f"/api/payroll/{run['id']}/lines/{line['id']}/payment",
        json={
            "paid_status": "paid",
            "paid_date": "2026-12-31",
            "payment_reference": "BANK-1",
        },
        headers=auth,
    ).json()
    paid_line = next(item for item in paid["lines"] if item["id"] == line["id"])
    assert paid_line["paid_status"] == "paid"
    payslip = client.get(
        f"/api/payroll/{run['id']}/lines/{line['id']}/payslip.pdf", headers=auth
    )
    assert payslip.status_code == 200
    assert payslip.content.startswith(b"%PDF")


def test_reports_and_export(client, auth):
    _payroll_setup(client, auth)
    client.post("/api/payroll", json={"month": "2026-12"}, headers=auth)
    for name in [
        "employee-register",
        "leave-summary",
        "payroll-register",
    ]:
        assert client.get(f"/api/reports/{name}.csv", headers=auth).status_code == 200
        pdf = client.get(f"/api/reports/{name}.pdf", headers=auth)
        assert pdf.content.startswith(b"%PDF")
    attendance = client.get(
        "/api/reports/attendance-summary.csv?month=2026-12", headers=auth
    )
    assert attendance.status_code == 200
    assert (
        client.get("/api/reports/attendance-summary.csv", headers=auth).status_code
        == 422
    )
    bundle = client.get("/api/export/all.zip", headers=auth)
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        names = set(archive.namelist())
    assert {"employee-register.csv", "payroll-register.csv", "company.json"} <= names


def test_backup_restore_and_corrupt_rejection(client, auth):
    emp = make_employee(client, auth, name="Before Backup")
    backup = client.post("/api/backup", headers=auth)
    assert backup.status_code == 200
    with zipfile.ZipFile(io.BytesIO(backup.content)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        db_bytes = archive.read("database.db")
    assert manifest["files"]["database.db"] == hashlib.sha256(db_bytes).hexdigest()
    # Corrupt backup must be rejected without damaging current data
    corrupt = io.BytesIO()
    with zipfile.ZipFile(corrupt, "w") as archive:
        archive.writestr("database.db", b"not a database")
        archive.writestr(
            "manifest.json",
            json.dumps({"files": {"database.db": "0" * 64}}),
        )
    rejected = client.post(
        "/api/backup/restore",
        files={"file": ("backup.zip", corrupt.getvalue(), "application/zip")},
        data={"confirm": "true"},
        headers=auth,
    )
    assert rejected.status_code == 422
    assert client.get("/api/employees", headers=auth).json()["active_count"] == 1
    # Change data, then restore the good backup
    client.post(f"/api/employees/{emp['id']}/archive", headers=auth)
    assert client.get("/api/employees", headers=auth).json()["active_count"] == 0
    restored = client.post(
        "/api/backup/restore",
        files={"file": ("backup.zip", backup.content, "application/zip")},
        data={"confirm": "true"},
        headers=auth,
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["ok"] is True
    assert restored.json()["safety_backup"]
    # Restore invalidates all sessions; the old token is dead.
    assert client.get("/api/employees", headers=auth).status_code == 401
    from tests.conftest import relogin

    assert (
        client.get("/api/employees", headers=relogin(client)).json()["active_count"]
        == 1
    )


def test_dashboard_company_holidays(client, auth):
    make_employee(client, auth)
    dashboard = client.get("/api/dashboard", headers=auth).json()
    assert dashboard["active_employees"] == 1
    assert dashboard["employee_limit"] == 10
    assert dashboard["latest_payroll"] is None
    updated = client.put(
        "/api/company",
        json={"unpaid_divisor_days": 26, "auto_lock_minutes": 10},
        headers=auth,
    ).json()
    assert updated["unpaid_divisor_days"] == 26
    holiday = client.post(
        "/api/holidays",
        json={"date": "2026-12-25", "name": "Quaid Day"},
        headers=auth,
    )
    assert holiday.status_code == 201
    assert (
        client.post(
            "/api/holidays",
            json={"date": "2026-12-25", "name": "Duplicate"},
            headers=auth,
        ).status_code
        == 409
    )
    assert client.delete(
        f"/api/holidays/{holiday.json()['id']}", headers=auth
    ).json() == {"ok": True}
