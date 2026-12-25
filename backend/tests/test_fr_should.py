"""Should-scope FRs: operator role (AUTH-004), encrypted backup
(DATA-005), scheduled backup config (DATA-003), setup data-directory
choice (INS-002), signed manual updates (UPD-001/002/003)."""

import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
)

from app.core.config import get_settings
from app.services.backup import decrypt_backup, is_encrypted_backup
from tests.conftest import make_employee


def _make_operator(client, auth):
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
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['token']}"}, created.json()


def test_operator_permissions_backend_enforced(client, auth):
    operator, _ = _make_operator(client, auth)
    # Allowed: employees, attendance, leave, payroll prepare, reports.
    emp = make_employee(client, operator, name="By Operator")
    assert (
        client.post(
            "/api/attendance/bulk",
            json={
                "date": "2026-12-01",
                "entries": [{"employee_id": emp["id"], "status": "present"}],
            },
            headers=operator,
        ).status_code
        == 200
    )
    client.put(
        f"/api/employees/{emp['id']}/salary-structure",
        json={"basic_minor": 100_000, "components": []},
        headers=operator,
    )
    run = client.post("/api/payroll", json={"month": "2026-12"}, headers=operator)
    assert run.status_code == 201
    run = run.json()
    line = run["lines"][0]
    assert (
        client.post(
            f"/api/payroll/{run['id']}/lines/{line['id']}/one-time",
            json={"description": "Bonus", "kind": "earning", "amount_minor": 100},
            headers=operator,
        ).status_code
        == 200
    )
    assert client.get("/api/company", headers=operator).status_code == 200
    assert client.get("/api/backup/status", headers=operator).status_code == 200
    # Forbidden: config, restore/backup, finalize/payment, user admin.
    forbidden = [
        ("PUT", "/api/company", {"name": "Hacked"}),
        ("POST", "/api/holidays", {"date": "2026-12-25", "name": "X"}),
        ("POST", "/api/leave-categories", {"name": "X", "is_paid": True}),
        ("POST", f"/api/payroll/{run['id']}/finalize", {"confirm": True}),
        (
            "POST",
            f"/api/payroll/{run['id']}/lines/{line['id']}/payment",
            {"paid_status": "paid"},
        ),
        ("POST", "/api/backup", None),
        ("GET", "/api/users", None),
        (
            "POST",
            "/api/users",
            {
                "username": "evil",
                "display_name": "Evil",
                "password": "evil-pass-1",
                "role": "admin",
            },
        ),
        ("PUT", "/api/backup/config", {"interval_days": 1}),
        ("GET", "/api/export/all.zip", None),
        ("GET", "/api/update/status", None),
    ]
    for method, url, payload in forbidden:
        response = client.request(method, url, json=payload, headers=operator)
        assert response.status_code == 403, (method, url, response.text)
        assert response.json()["code"] == "forbidden"
    restore = client.post(
        "/api/backup/restore",
        files={"file": ("b.zip", b"junk", "application/zip")},
        data={"confirm": "true"},
        headers=operator,
    )
    assert restore.status_code == 403
    # Admin still can finalize.
    assert (
        client.post(
            f"/api/payroll/{run['id']}/finalize",
            json={"confirm": True},
            headers=auth,
        ).status_code
        == 200
    )


def test_user_management_protections(client, auth):
    operator, operator_user = _make_operator(client, auth)
    duplicate = client.post(
        "/api/users",
        json={
            "username": "operator",
            "display_name": "Dup",
            "password": "password123",
            "role": "operator",
        },
        headers=auth,
    )
    assert duplicate.status_code == 409
    users = client.get("/api/users", headers=auth).json()["items"]
    admin_user = next(u for u in users if u["role"] == "admin")
    # Last admin cannot be demoted or deleted; self-delete refused.
    assert (
        client.put(
            f"/api/users/{admin_user['id']}",
            json={"role": "operator"},
            headers=auth,
        ).status_code
        == 409
    )
    assert (
        client.delete(f"/api/users/{admin_user['id']}", headers=auth).status_code == 409
    )
    # Password reset revokes operator sessions.
    assert client.get("/api/auth/me", headers=operator).status_code == 200
    client.put(
        f"/api/users/{operator_user['id']}",
        json={"password": "new-operator-pass"},
        headers=auth,
    )
    assert client.get("/api/auth/me", headers=operator).status_code == 401
    # Delete operator.
    assert client.delete(f"/api/users/{operator_user['id']}", headers=auth).json() == {
        "ok": True
    }
    assert (
        client.post(
            "/api/auth/login",
            json={"username": "operator", "password": "new-operator-pass"},
        ).status_code
        == 401
    )


def test_encrypted_backup_roundtrip_and_wrong_passphrase(client, auth):
    emp = make_employee(client, auth, name="Secret Person")
    short = client.post("/api/backup", json={"passphrase": "short"}, headers=auth)
    assert short.status_code == 500
    backup = client.post(
        "/api/backup", json={"passphrase": "correct horse battery"}, headers=auth
    )
    assert backup.status_code == 200
    assert "zip.enc" in backup.headers["content-disposition"]
    assert is_encrypted_backup(backup.content)
    assert b"Secret Person" not in backup.content
    inner = decrypt_backup(backup.content, "correct horse battery")
    with zipfile.ZipFile(io.BytesIO(inner)) as archive:
        assert "database.db" in archive.namelist()
    # Wrong / missing passphrase rejected, data untouched.
    client.post(f"/api/employees/{emp['id']}/archive", headers=auth)
    for data in ({"confirm": "true"}, {"confirm": "true", "passphrase": "wrong-pass"}):
        rejected = client.post(
            "/api/backup/restore",
            files={"file": ("b.zip.enc", backup.content, "application/zip")},
            data=data,
            headers=auth,
        )
        assert rejected.status_code == 422, rejected.text
    assert client.get("/api/employees", headers=auth).json()["active_count"] == 0
    restored = client.post(
        "/api/backup/restore",
        files={"file": ("b.zip.enc", backup.content, "application/zip")},
        data={"confirm": "true", "passphrase": "correct horse battery"},
        headers=auth,
    )
    assert restored.status_code == 200, restored.text
    from tests.conftest import relogin

    assert (
        client.get("/api/employees", headers=relogin(client)).json()["active_count"]
        == 1
    )


def test_scheduled_backup_config_and_destination(client, auth, tmp_path):
    destination = tmp_path / "external-drive"
    # Relative destination rejected; not configured -> scheduled refused.
    assert (
        client.put(
            "/api/backup/config",
            json={"interval_days": 3, "destination_dir": "relative/path"},
            headers=auth,
        ).status_code
        == 422
    )
    assert client.post("/api/backup/scheduled", headers=auth).status_code == 422
    config = client.put(
        "/api/backup/config",
        json={
            "interval_days": 3,
            "destination_dir": str(destination),
            "enabled": True,
        },
        headers=auth,
    )
    assert config.status_code == 200, config.text
    assert destination.is_dir()
    status = client.get("/api/backup/status", headers=auth).json()
    assert status["due_after_days"] == 3
    assert status["destination_configured"] is True
    assert status["backup_due"] is True
    # Scheduled run writes a verified backup to the destination.
    run = client.post("/api/backup/scheduled", json={}, headers=auth)
    assert run.status_code == 200, run.text
    assert run.json()["skipped"] is False
    saved = Path(run.json()["saved_to"])
    assert saved.parent == destination and saved.exists()
    assert client.get("/api/backup/status", headers=auth).json()["backup_due"] is False
    # Not due -> skipped unless forced.
    skipped = client.post("/api/backup/scheduled", json={}, headers=auth).json()
    assert skipped["skipped"] is True
    forced = client.post(
        "/api/backup/scheduled", json={"force": True}, headers=auth
    ).json()
    assert forced["skipped"] is False
    # Manual backup also copies to destination and says so.
    manual = client.post("/api/backup", headers=auth)
    assert manual.headers["x-backup-saved-to"].startswith(str(destination))


def test_setup_data_dir_choice_next_launch(client, tmp_path):
    chosen = tmp_path / "chosen-data"
    bad = client.post(
        "/api/setup",
        json={
            "admin_name": "Admin",
            "username": "admin",
            "password": "password123",
            "company_name": "Acme",
            "data_dir_confirmed": True,
            "data_dir": "relative/dir",
        },
    )
    assert bad.status_code == 422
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
            "data_dir": str(chosen),
        },
    )
    assert setup.status_code == 201, setup.text
    body = setup.json()
    assert body["data_dir"] == str(chosen.resolve())
    assert body["data_dir_applies"] == "next_launch"
    assert body["restart_required"] is True
    assert body["existing_database_detected"] is False
    for sub in ("files", "backups", "logs"):
        assert (chosen / sub).is_dir()
    # Just-created database copied so next launch keeps the setup.
    assert (chosen / "hr_payroll.db").exists()
    # Unauthenticated status must not leak paths once setup is done;
    # the authenticated view still shows them. (Clear the session
    # cookie setup set, or the "anon" call would be authenticated.)
    client.cookies.clear()
    anon = client.get("/api/setup/status").json()
    assert anon["setup_complete"] is True
    assert anon["company_name"] is None
    assert anon["data_dir"] is None
    assert anon["configured_data_dir"] is None
    assert anon["restart_required"] is True
    status = client.get(
        "/api/setup/status",
        headers={"Authorization": f"Bearer {body['token']}"},
    ).json()
    assert status["configured_data_dir"] == str(chosen.resolve())
    assert status["restart_required"] is True


def _update_package(private_key, version="0.2.0", tamper=False):
    payload = {"payload/app.txt": b"new program files"}
    manifest = {
        "app": "syftnex-hr-payroll-desktop",
        "version": version,
        "release_notes": "Test update",
        "files": {n: hashlib.sha256(d).hexdigest() for n, d in payload.items()},
    }
    manifest_bytes = json.dumps(manifest).encode()
    signature = private_key.sign(manifest_bytes)
    if tamper:
        payload = {"payload/app.txt": b"tampered"}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("manifest.json", manifest_bytes)
        archive.writestr("manifest.sig", signature)
        for name, data in payload.items():
            archive.writestr(name, data)
    return buffer.getvalue()


@pytest.fixture()
def update_key(monkeypatch):
    private_key = Ed25519PrivateKey.generate()
    public_hex = (
        private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
    )
    monkeypatch.setenv("HRPAYROLL_UPDATE_PUBLIC_KEY", public_hex)
    get_settings.cache_clear()
    yield private_key
    get_settings.cache_clear()


def test_signed_update_verify_and_apply(client, auth, update_key):
    make_employee(client, auth)
    package = _update_package(update_key)
    verified = client.post(
        "/api/update/verify",
        files={"file": ("update.zip", package, "application/zip")},
        headers=auth,
    )
    assert verified.status_code == 200, verified.text
    assert verified.json()["version"] == "0.2.0"
    # Tampered payload and wrong-key packages are refused.
    tampered = client.post(
        "/api/update/verify",
        files={
            "file": (
                "update.zip",
                _update_package(update_key, tamper=True),
                "application/zip",
            )
        },
        headers=auth,
    )
    assert tampered.status_code == 422
    other_key = Ed25519PrivateKey.generate()
    wrong_key = client.post(
        "/api/update/verify",
        files={"file": ("update.zip", _update_package(other_key), "application/zip")},
        headers=auth,
    )
    assert wrong_key.status_code == 422
    # Apply: verified backup + staged payload + migration.
    applied = client.post(
        "/api/update/apply",
        files={"file": ("update.zip", package, "application/zip")},
        data={"confirm": "true"},
        headers=auth,
    )
    assert applied.status_code == 200, applied.text
    body = applied.json()
    assert body["restart_required"] is True
    assert Path(body["safety_backup"]).exists()
    assert (Path(body["staged_to"]) / "payload" / "app.txt").exists()
    status = client.get("/api/update/status", headers=auth).json()
    assert status["staged_version"] == "0.2.0"
    assert status["public_key_configured"] is True
    assert client.get("/api/employees", headers=auth).json()["active_count"] == 1


def test_update_refused_without_public_key(client, auth, monkeypatch):
    monkeypatch.delenv("HRPAYROLL_UPDATE_PUBLIC_KEY", raising=False)
    get_settings.cache_clear()
    try:
        package = _update_package(Ed25519PrivateKey.generate())
        response = client.post(
            "/api/update/verify",
            files={"file": ("update.zip", package, "application/zip")},
            headers=auth,
        )
        assert response.status_code == 422
        assert "public key" in response.json()["detail"]
        status = client.get("/api/update/status", headers=auth).json()
        assert status["public_key_configured"] is False
    finally:
        get_settings.cache_clear()


def test_update_migration_failure_preserves_backup_and_data(
    client, auth, update_key, monkeypatch
):
    make_employee(client, auth, name="Keep Me")
    import app.api.admin_routes as admin_routes

    def failing_upgrade(revision="head"):
        raise RuntimeError("migration boom")

    monkeypatch.setattr(admin_routes, "run_alembic_upgrade", failing_upgrade)
    package = _update_package(update_key, version="0.3.0")
    response = client.post(
        "/api/update/apply",
        files={"file": ("update.zip", package, "application/zip")},
        data={"confirm": "true"},
        headers=auth,
    )
    assert response.status_code == 500
    assert "pre-update backup preserved" in response.json()["detail"]
    from app.core.paths import backups_dir

    assert list(backups_dir().glob("pre-update-backup-*.zip.enc"))
    employees = client.get("/api/employees", headers=auth).json()
    assert employees["active_count"] == 1
    assert employees["items"][0]["name"] == "Keep Me"
