"""FR gap fixes: logo (CMP-001), full backup (DATA-002), prompted
backup (DATA-003), finalized-only payslip (OUT-001), pre-migration
verified backup (UPD-002/003), documented data dirs (INS-003)."""

import hashlib
import io
import json
import struct
import zipfile
import zlib
from datetime import timedelta
from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.paths import ensure_data_dirs
from app.db.models import utcnow
from app.db.session import SessionLocal
from app.migrate import run_migration
from app.services.backup import (
    BackupError,
    decrypt_backup,
    is_encrypted_backup,
    record_backup,
    verify_backup_bytes,
    write_verified_backup,
)
from tests.conftest import make_employee


def _png(width=4, height=2):
    def chunk(kind, data):
        body = kind + data
        return (
            struct.pack(">I", len(data))
            + body
            + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + bytes([255, 0, 0] * width) for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def _upload_logo(client, auth, data=None):
    return client.post(
        "/api/company/logo",
        files={"file": ("logo.png", data if data is not None else _png(), "image/png")},
        headers=auth,
    )


def test_company_logo_upload_serve_delete(client, auth):
    company = client.get("/api/company", headers=auth).json()
    assert company["has_logo"] is False
    assert company["logo_url"] is None
    assert company["payroll_period"] == "monthly"
    assert client.get("/api/company/logo", headers=auth).status_code == 404
    # Auth required, non-image rejected.
    assert (
        client.post(
            "/api/company/logo",
            files={"file": ("logo.png", _png(), "image/png")},
        ).status_code
        == 401
    )
    assert _upload_logo(client, auth, b"not an image").status_code == 422
    uploaded = _upload_logo(client, auth)
    assert uploaded.status_code == 200, uploaded.text
    assert uploaded.json()["has_logo"] is True
    assert uploaded.json()["logo_url"] == "/api/company/logo"
    served = client.get("/api/company/logo", headers=auth)
    assert served.status_code == 200
    assert served.content == _png()
    assert served.headers["content-type"] == "image/png"
    assert client.get("/api/company/logo").status_code == 401
    deleted = client.delete("/api/company/logo", headers=auth)
    assert deleted.json()["has_logo"] is False
    assert client.get("/api/company/logo", headers=auth).status_code == 404
    # Only monthly payroll period in v1.
    assert (
        client.put(
            "/api/company", json={"payroll_period": "weekly"}, headers=auth
        ).status_code
        == 422
    )


def test_backup_includes_files_and_restore_replaces_them(client, auth):
    _upload_logo(client, auth)
    backup = client.post("/api/backup", headers=auth)
    assert backup.status_code == 200
    with zipfile.ZipFile(io.BytesIO(backup.content)) as archive:
        names = set(archive.namelist())
        manifest = json.loads(archive.read("manifest.json"))
        logo = archive.read("files/company-logo.png")
    assert {"database.db", "manifest.json", "files/company-logo.png"} <= names
    assert (
        manifest["files"]["files/company-logo.png"] == hashlib.sha256(logo).hexdigest()
    )
    assert set(manifest["files"]) == names - {"manifest.json"}
    # Remove logo + add a stray file, then restore: logo returns, stray goes.
    client.delete("/api/company/logo", headers=auth)
    from app.core.paths import files_dir

    files_dir().mkdir(parents=True, exist_ok=True)
    (files_dir() / "stray.txt").write_text("stray")
    restored = client.post(
        "/api/backup/restore",
        files={"file": ("backup.zip", backup.content, "application/zip")},
        data={"confirm": "true"},
        headers=auth,
    )
    assert restored.status_code == 200, restored.text
    from tests.conftest import relogin

    assert client.get("/api/company/logo", headers=relogin(client)).content == _png()
    assert not (files_dir() / "stray.txt").exists()


def _zip(members):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def test_restore_rejects_traversal_and_checksum_mismatch(client, auth):
    make_employee(client, auth)
    good = client.post("/api/backup", headers=auth).content
    with zipfile.ZipFile(io.BytesIO(good)) as archive:
        db_bytes = archive.read("database.db")
    for evil_name in ("files/../evil.txt", "../evil.txt", "files/../../evil"):
        members = {"database.db": db_bytes, evil_name: b"evil"}
        manifest = {
            "files": {n: hashlib.sha256(d).hexdigest() for n, d in members.items()}
        }
        payload = _zip({**members, "manifest.json": json.dumps(manifest)})
        with pytest.raises(BackupError):
            verify_backup_bytes(payload)
        rejected = client.post(
            "/api/backup/restore",
            files={"file": ("b.zip", payload, "application/zip")},
            data={"confirm": "true"},
            headers=auth,
        )
        assert rejected.status_code == 422
    # File member whose checksum does not match the manifest.
    members = {"database.db": db_bytes, "files/company-logo.png": _png()}
    manifest = {
        "files": {
            "database.db": hashlib.sha256(db_bytes).hexdigest(),
            "files/company-logo.png": "0" * 64,
        }
    }
    payload = _zip({**members, "manifest.json": json.dumps(manifest)})
    with pytest.raises(BackupError):
        verify_backup_bytes(payload)
    # Current data untouched by all rejected restores.
    assert client.get("/api/employees", headers=auth).json()["active_count"] == 1


def test_old_backup_without_files_still_restores(client, auth):
    make_employee(client, auth)
    good = client.post("/api/backup", headers=auth).content
    with zipfile.ZipFile(io.BytesIO(good)) as archive:
        db_bytes = archive.read("database.db")
    manifest = {"files": {"database.db": hashlib.sha256(db_bytes).hexdigest()}}
    payload = _zip({"database.db": db_bytes, "manifest.json": json.dumps(manifest)})
    restored = client.post(
        "/api/backup/restore",
        files={"file": ("b.zip", payload, "application/zip")},
        data={"confirm": "true"},
        headers=auth,
    )
    assert restored.status_code == 200, restored.text
    from tests.conftest import relogin

    assert (
        client.get("/api/employees", headers=relogin(client)).json()["active_count"]
        == 1
    )


def test_prompted_backup_status(client, auth):
    status = client.get("/api/backup/status", headers=auth).json()
    assert status == {
        "last_backup_at": None,
        "backup_due": True,
        "due_after_days": 7,
        "days_since_backup": None,
        "scheduled_enabled": True,
        "destination_configured": False,
    }
    assert client.get("/api/dashboard", headers=auth).json()["backup_due"] is True
    assert client.post("/api/backup", headers=auth).status_code == 200
    status = client.get("/api/backup/status", headers=auth).json()
    assert status["backup_due"] is False
    assert status["last_backup_at"] is not None
    assert status["days_since_backup"] == 0
    # Backdate beyond the prompt interval -> due again.
    with SessionLocal() as session:
        record_backup(session, utcnow() - timedelta(days=8))
    status = client.get("/api/backup/status", headers=auth).json()
    assert status["backup_due"] is True
    assert status["days_since_backup"] == 8


def test_payslip_requires_finalized_run_and_includes_logo(client, auth):
    emp = make_employee(client, auth)
    client.put(
        f"/api/employees/{emp['id']}/salary-structure",
        json={"basic_minor": 3_000_000, "components": []},
        headers=auth,
    )
    _upload_logo(client, auth)
    run = client.post("/api/payroll", json={"month": "2026-12"}, headers=auth).json()
    line = run["lines"][0]
    draft = client.get(
        f"/api/payroll/{run['id']}/lines/{line['id']}/payslip.pdf", headers=auth
    )
    assert draft.status_code == 409
    assert draft.json()["code"] == "payroll_not_finalized"
    client.post(
        f"/api/payroll/{run['id']}/finalize", json={"confirm": True}, headers=auth
    )
    payslip = client.get(
        f"/api/payroll/{run['id']}/lines/{line['id']}/payslip.pdf", headers=auth
    )
    assert payslip.status_code == 200
    assert payslip.content.startswith(b"%PDF")
    assert b"/Subtype /Image" in payslip.content  # company logo embedded


def test_migration_aborts_when_backup_fails(tmp_path):
    database = tmp_path / "hr.db"
    database.write_bytes(b"existing")
    upgraded = []

    def failing_backup(_destination):
        raise BackupError("disk full")

    with pytest.raises(BackupError):
        run_migration(
            backup_fn=failing_backup,
            upgrade_fn=upgraded.append,
            database_file=database,
            backup_destination=tmp_path / "pre.zip",
        )
    assert upgraded == []  # migration never ran


def test_migration_failure_preserves_backup(tmp_path):
    database = tmp_path / "hr.db"
    database.write_bytes(b"existing")
    backup_path = tmp_path / "pre.zip"

    def ok_backup(destination):
        destination.write_bytes(b"verified backup")
        return destination

    def failing_upgrade(_revision):
        raise RuntimeError("migration boom")

    with pytest.raises(RuntimeError):
        run_migration(
            backup_fn=ok_backup,
            upgrade_fn=failing_upgrade,
            database_file=database,
            backup_destination=backup_path,
        )
    assert backup_path.read_bytes() == b"verified backup"
    assert database.read_bytes() == b"existing"  # data not deleted/reset


def test_migration_fresh_install_skips_backup(tmp_path):
    upgraded = []
    result = run_migration(
        backup_fn=lambda dest: pytest.fail("backup should be skipped"),
        upgrade_fn=upgraded.append,
        database_file=tmp_path / "missing.db",
    )
    assert result is None
    assert upgraded == ["head"]


def test_write_verified_backup_roundtrip(client, auth, tmp_path):
    _upload_logo(client, auth)
    destination = tmp_path / "backups" / "pre-migration.zip"
    with SessionLocal() as session:
        written = write_verified_backup(destination, session=session)
    # Automatic backups are data-key encrypted (.enc suffix added).
    assert written.name == destination.name + ".enc"
    assert is_encrypted_backup(written.read_bytes())
    _manifest, _db, files = verify_backup_bytes(
        decrypt_backup(written.read_bytes(), None)
    )
    assert files["company-logo.png"] == _png()


def test_documented_data_dirs_created(tmp_path):
    settings = Settings(data_dir=tmp_path / "data")
    paths = ensure_data_dirs(settings)
    for name in ("data", "files", "backups", "logs"):
        assert paths[name].is_dir(), name
    assert Path(paths["files"]).name == "files"


def test_currency_snapshot_divisor_edit_and_correction_reason(client, auth):
    emp = make_employee(client, auth)
    # Monthly salary basis only in v1.
    assert (
        client.post(
            "/api/employees",
            json={"name": "Weekly", "salary_basis": "weekly"},
            headers=auth,
        ).status_code
        == 422
    )
    client.put(
        f"/api/employees/{emp['id']}/salary-structure",
        json={"basic_minor": 3_000_000, "components": []},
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
    # Correcting saved attendance without a reason is rejected.
    no_reason = client.post(
        "/api/attendance/bulk",
        json={
            "date": "2026-12-01",
            "entries": [{"employee_id": emp["id"], "status": "present"}],
        },
        headers=auth,
    )
    assert no_reason.status_code == 422
    assert no_reason.json()["code"] == "correction_reason_required"
    run = client.post("/api/payroll", json={"month": "2026-12"}, headers=auth).json()
    assert run["currency"] == "PKR"
    assert run["lines"][0]["deductions_minor"] == 100_000  # divisor 30
    # Divisor editable before finalization via recompute.
    run = client.post(
        f"/api/payroll/{run['id']}/recompute",
        json={"unpaid_divisor_days": 10},
        headers=auth,
    ).json()
    assert run["unpaid_divisor_days"] == 10
    assert run["lines"][0]["deductions_minor"] == 300_000
    client.post(
        f"/api/payroll/{run['id']}/finalize", json={"confirm": True}, headers=auth
    )
    # Company currency change does not rewrite the finalized run.
    client.put("/api/company", json={"currency": "USD"}, headers=auth)
    fetched = client.get(f"/api/payroll/{run['id']}", headers=auth).json()
    assert fetched["currency"] == "PKR"
    assert fetched["lines"][0]["net_minor"] == run["lines"][0]["net_minor"]


def test_leave_default_days_counts_working_days(client, auth):
    emp = make_employee(client, auth)
    items = client.get("/api/leave-categories", headers=auth).json()["items"]
    annual = next(c["id"] for c in items if c["name"] == "Annual")
    # 2026-12-04 is Friday; Fri-Mon = 2 working days (Mon-Fri week).
    leave = client.post(
        "/api/leave",
        json={
            "employee_id": emp["id"],
            "category_id": annual,
            "start_date": "2026-12-04",
            "end_date": "2026-12-07",
        },
        headers=auth,
    )
    assert leave.status_code == 201, leave.text
    assert leave.json()["days"] == 2
