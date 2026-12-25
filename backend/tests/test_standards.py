"""Regression tests for the standards compliance pass.

Covers RFC 9457 errors, strict request validation, CSV formula
injection, bulk-attendance validation, and update/backup hardening.
"""

import io
import json
import zipfile

import pytest

from app.services.backup import BackupError, decrypt_backup
from app.services.update import UpdateError, stage_update_payload
from tests.conftest import make_employee


def test_errors_are_rfc9457_problem_details(client, auth):
    response = client.get("/api/employees/9999", headers=auth)
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["status"] == 404
    assert body["code"] == "not_found"
    assert body["detail"] == "Employee not found"
    assert body["title"] == "Not Found"
    assert body["requestId"] == response.headers["x-request-id"]


def test_unknown_route_and_method_are_problem_details(client, auth):
    missing = client.get("/api/no-such-route", headers=auth)
    assert missing.status_code == 404
    assert missing.json()["code"] == "not_found"
    wrong_method = client.patch("/api/employees", headers=auth)
    assert wrong_method.status_code == 405
    assert wrong_method.json()["code"] == "method_not_allowed"


def test_request_id_is_bounded_and_validated(client, auth):
    ok = client.get("/api/employees/9999", headers={**auth, "X-Request-ID": "req-123"})
    assert ok.json()["requestId"] == "req-123"
    hostile = client.get(
        "/api/employees/9999",
        headers={**auth, "X-Request-ID": "x" * 500},
    )
    assert hostile.json()["requestId"] != "x" * 500
    assert len(hostile.json()["requestId"]) <= 64


def test_validation_error_lists_fields(client, auth):
    response = client.post("/api/employees", json={"name": ""}, headers=auth)
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["errors"][0]["field"] == "name"


def test_unknown_request_fields_are_rejected(client, auth):
    response = client.post(
        "/api/employees",
        json={"name": "Sarah Khan", "is_admin": True},
        headers=auth,
    )
    assert response.status_code == 422


def test_invalid_enum_and_money_bounds_are_rejected(client, auth):
    employee = make_employee(client, auth)
    bad_kind = client.put(
        f"/api/employees/{employee['id']}/salary-structure",
        json={
            "basic_minor": 100,
            "components": [{"name": "X", "kind": "bogus", "amount_minor": 1}],
        },
        headers=auth,
    )
    assert bad_kind.status_code == 422
    huge = client.put(
        f"/api/employees/{employee['id']}/salary-structure",
        json={"basic_minor": 10**30, "components": []},
        headers=auth,
    )
    assert huge.status_code == 422


def test_employee_code_charset_is_enforced(client, auth):
    response = client.post(
        "/api/employees",
        json={"name": "Sarah Khan", "code": 'bad"code'},
        headers=auth,
    )
    assert response.status_code == 422


def test_csv_export_neutralises_formula_injection(client, auth):
    make_employee(client, auth, name="=2+5+cmd|' /C calc'!A0")
    exported = client.get("/api/employees/export.csv", headers=auth)
    assert exported.status_code == 200
    assert "'=2+5" in exported.text
    assert exported.headers["x-content-type-options"] == "nosniff"


def test_bulk_attendance_rejects_duplicates_without_partial_save(client, auth):
    employee = make_employee(client, auth)
    response = client.post(
        "/api/attendance/bulk",
        json={
            "date": "2026-12-23",
            "entries": [
                {"employee_id": employee["id"], "status": "present"},
                {"employee_id": employee["id"], "status": "absent"},
            ],
        },
        headers=auth,
    )
    assert response.status_code == 422
    assert response.json()["code"] == "duplicate_attendance_entry"
    day = client.get("/api/attendance?date=2026-12-23", headers=auth).json()
    assert day["items"][0]["status"] is None


def test_company_patch_clears_nullable_and_rejects_null_name(client, auth):
    saved = client.put("/api/company", json={"address": "1 Main Street"}, headers=auth)
    assert saved.json()["address"] == "1 Main Street"
    cleared = client.put("/api/company", json={"address": None}, headers=auth)
    assert cleared.json()["address"] is None
    rejected = client.put("/api/company", json={"name": None}, headers=auth)
    assert rejected.status_code == 422
    bad_currency = client.put("/api/company", json={"currency": "PK"}, headers=auth)
    assert bad_currency.status_code == 422
    bad_zone = client.put("/api/company", json={"timezone": "Not/AZone"}, headers=auth)
    assert bad_zone.status_code == 422


def test_report_filters_are_validated(client, auth):
    bad_status = client.get(
        "/api/reports/employee-register.csv?status=banana", headers=auth
    )
    assert bad_status.status_code == 422
    bad_month = client.get("/api/reports/leave-summary.csv?month=2026-13", headers=auth)
    assert bad_month.status_code == 422


def test_update_staging_rejects_traversal_version(tmp_path):
    with pytest.raises(UpdateError):
        stage_update_payload("..", {"file.txt": b"x"}, tmp_path / "updates")


def test_decrypt_backup_rejects_malformed_header():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("encryption.json", json.dumps(["not", "a", "dict"]))
        archive.writestr("encrypted.bin", b"ciphertext")
    with pytest.raises(BackupError):
        decrypt_backup(buffer.getvalue(), "passphrase123")
