"""Security fixes 1/2/4/5/6/7: column encryption + key management,
encrypted automatic backups, persistent login throttling, atomic
payroll finalize, filesystem permissions, rotating log handler.
"""

import base64
import logging
import logging.handlers
import os
import sqlite3
import stat
import sys
import threading
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, text

from app.core import encryption, fsperms
from app.core.config import Settings, write_config_file
from app.core.encryption import (
    EncryptionKeyError,
    get_data_key,
    reset_key_cache,
)
from app.core.fsperms import write_private_bytes
from app.core.paths import ensure_data_dirs
from app.db.encrypted_types import (
    encrypt_plaintext_columns,
    plaintext_sensitive_count,
)
from app.db.models import AuditLog, LoginAttempt, PayrollRun, User, utcnow
from app.db.session import SessionLocal, engine
from app.services import login_throttle
from app.services.backup import (
    BackupError,
    backup_encryption_kind,
    db_path,
    decrypt_backup,
    encrypt_backup_with_data_key,
    is_encrypted_backup,
    verify_backup_bytes,
    write_verified_backup,
)
from tests.conftest import make_employee, relogin

POSIX_ONLY = pytest.mark.skipif(sys.platform == "win32", reason="POSIX mode bits")

CNIC = "35202-1234567-1"
BANK = "Meezan Bank PK36MEZN0001234567890123"


def _sensitive_employee(client, auth):
    emp = make_employee(
        client,
        auth,
        cnic=CNIC,
        bank_details=BANK,
        phone="+92-300-7654321",
        email="sarah.private@example.com",
        address="12 Secret Street, Lahore",
        emergency_contact="Brother +92-321-7654321",
    )
    client.put(
        f"/api/employees/{emp['id']}/salary-structure",
        json={
            "basic_minor": 3_141_592,
            "components": [
                {"name": "Transport", "kind": "earning", "amount_minor": 271_828}
            ],
        },
        headers=auth,
    )
    return emp


def _raw(sql, params=None):
    with engine.connect() as conn:
        return conn.execute(text(sql), params or {}).fetchall()


# ---------------------------------------------------------- item 1: columns


def test_sensitive_columns_encrypted_at_rest(client, auth):
    emp = _sensitive_employee(client, auth)
    rows = _raw(
        "SELECT cnic, bank_details, phone, email, address, "
        "emergency_contact FROM employees WHERE id = :id",
        {"id": emp["id"]},
    )
    for value in rows[0]:
        assert str(value).startswith("enc:v1:")
    salary = _raw("SELECT basic_minor FROM salary_structures")[0][0]
    component = _raw("SELECT amount_minor FROM salary_components")[0][0]
    assert str(salary).startswith("enc:v1:")
    assert str(component).startswith("enc:v1:")

    # Plaintext must not appear in the database file itself.
    with engine.begin() as conn:
        conn.execute(text("PRAGMA wal_checkpoint(TRUNCATE)"))
    db_bytes = db_path().read_bytes()
    for secret in (CNIC, BANK, "sarah.private@example.com", "3141592"):
        assert secret.encode() not in db_bytes

    # API still returns plaintext to authorized callers.
    fetched = client.get(f"/api/employees/{emp['id']}", headers=auth).json()
    assert fetched["cnic"] == CNIC
    assert fetched["bank_details"] == BANK
    structure = client.get(
        f"/api/employees/{emp['id']}/salary-structure", headers=auth
    ).json()
    assert structure["basic_minor"] == 3_141_592


def test_plaintext_migration_encrypts_in_place(client, auth):
    emp = _sensitive_employee(client, auth)
    # Simulate a pre-encryption database.
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE employees SET cnic = :v WHERE id = :id"),
            {"v": CNIC, "id": emp["id"]},
        )
        conn.execute(text("UPDATE salary_structures SET basic_minor = 123456"))
    assert plaintext_sensitive_count(engine) >= 2

    updated = encrypt_plaintext_columns(engine)
    assert updated >= 2
    assert plaintext_sensitive_count(engine) == 0
    assert encrypt_plaintext_columns(engine) == 0  # idempotent

    fetched = client.get(f"/api/employees/{emp['id']}", headers=auth).json()
    assert fetched["cnic"] == CNIC
    structure = client.get(
        f"/api/employees/{emp['id']}/salary-structure", headers=auth
    ).json()
    assert structure["basic_minor"] == 123456


def test_key_file_fallback_permissions_and_stability(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", key_store="file")
    reset_key_cache()
    try:
        key = get_data_key(settings)
        assert len(key) == 32
        key_file = tmp_path / "data" / ".data-key"
        assert key_file.exists()
        if sys.platform != "win32":
            assert stat.S_IMODE(key_file.stat().st_mode) == 0o600
            assert stat.S_IMODE((tmp_path / "data").stat().st_mode) == 0o700
        reset_key_cache()
        assert get_data_key(settings) == key  # same key re-read
    finally:
        reset_key_cache()


def test_malformed_key_file_fails_closed(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / ".data-key").write_text("not-a-key\n")
    reset_key_cache()
    try:
        with pytest.raises(EncryptionKeyError):
            get_data_key(Settings(data_dir=data, key_store="file"))
    finally:
        reset_key_cache()


def test_orphaned_key_id_fails_closed(tmp_path, monkeypatch):
    """Key id present but key unreachable: never generate a new key."""
    data = tmp_path / "data"
    data.mkdir()
    (data / ".key-id").write_text("data-key-v1-deadbeef\n")

    class EmptyKeyring:
        @staticmethod
        def get_password(service, username):
            return None

        @staticmethod
        def set_password(service, username, password):
            raise AssertionError("must not overwrite")

    monkeypatch.setattr(encryption, "_keyring_module", lambda: EmptyKeyring)
    reset_key_cache()
    try:
        with pytest.raises(EncryptionKeyError):
            get_data_key(Settings(data_dir=data, key_store="auto"))
        assert not (data / ".data-key").exists()
    finally:
        reset_key_cache()


def test_keyring_store_preferred_when_available(tmp_path, monkeypatch):
    store = {}

    class FakeKeyring:
        @staticmethod
        def get_password(service, username):
            return store.get((service, username))

        @staticmethod
        def set_password(service, username, password):
            store[(service, username)] = password

    monkeypatch.setattr(encryption, "_keyring_module", lambda: FakeKeyring)
    settings = Settings(data_dir=tmp_path / "data", key_store="auto")
    reset_key_cache()
    try:
        key = get_data_key(settings)
        assert len(store) == 1  # stored in the OS store
        assert (tmp_path / "data" / ".key-id").exists()
        assert not (tmp_path / "data" / ".data-key").exists()
        reset_key_cache()
        assert get_data_key(settings) == key  # read back from store
    finally:
        reset_key_cache()


def test_env_data_key(tmp_path):
    raw = bytes(range(32))
    settings = Settings(data_dir=tmp_path, data_key=base64.b64encode(raw).decode())
    reset_key_cache()
    try:
        assert get_data_key(settings) == raw
        with pytest.raises(EncryptionKeyError):
            get_data_key(Settings(data_dir=tmp_path, data_key="aGVsbG8="))
    finally:
        reset_key_cache()


def test_ciphertext_bound_to_column_context(client, auth):
    """AAD: transplanting ciphertext to another column fails."""
    emp = _sensitive_employee(client, auth)
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE employees SET phone = cnic WHERE id = :id"),
            {"id": emp["id"]},
        )
    with pytest.raises(Exception, match="decrypt"):
        client.get(f"/api/employees/{emp['id']}", headers=auth)


# ---------------------------------------------------------- item 2: backups


def test_automatic_backup_encrypted_and_restorable(client, auth, tmp_path):
    emp = _sensitive_employee(client, auth)
    destination = tmp_path / "external"
    client.put(
        "/api/backup/config",
        json={
            "interval_days": 7,
            "destination_dir": str(destination),
            "enabled": True,
        },
        headers=auth,
    )
    run = client.post("/api/backup/scheduled", json={"force": True}, headers=auth)
    assert run.status_code == 200, run.text
    saved = Path(run.json()["saved_to"])
    assert saved.name.endswith(".zip.enc")
    payload = saved.read_bytes()
    assert is_encrypted_backup(payload)
    assert backup_encryption_kind(payload) == "data-key"
    assert CNIC.encode() not in payload
    assert BANK.encode() not in payload
    if sys.platform != "win32":
        assert stat.S_IMODE(saved.stat().st_mode) == 0o600

    # Inner backup is portable (columns decrypted inside), verified.
    inner = decrypt_backup(payload, None)
    _manifest, inner_db, _files = verify_backup_bytes(inner)
    probe = tmp_path / "inner.db"
    probe.write_bytes(inner_db)
    conn = sqlite3.connect(probe)
    try:
        stored_cnic = conn.execute("SELECT cnic FROM employees").fetchone()[0]
    finally:
        conn.close()
    assert stored_cnic == CNIC

    # Restore through the API with no passphrase (data key used),
    # then columns are re-encrypted under the local key.
    client.post(f"/api/employees/{emp['id']}/archive", headers=auth)
    restored = client.post(
        "/api/backup/restore",
        files={"file": (saved.name, payload, "application/zip")},
        data={"confirm": "true"},
        headers=auth,
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["safety_backup"].endswith(".zip.enc")
    headers = relogin(client)
    fetched = client.get(f"/api/employees/{emp['id']}", headers=headers).json()
    assert fetched["cnic"] == CNIC
    assert fetched["status"] == "active"
    raw_cnic = _raw("SELECT cnic FROM employees WHERE id = :id", {"id": emp["id"]})[0][
        0
    ]
    assert str(raw_cnic).startswith("enc:v1:")


def test_manual_backup_destination_copy_encrypted(client, auth, tmp_path):
    _sensitive_employee(client, auth)
    destination = tmp_path / "external"
    client.put(
        "/api/backup/config",
        json={
            "interval_days": 7,
            "destination_dir": str(destination),
            "enabled": True,
        },
        headers=auth,
    )
    manual = client.post("/api/backup", headers=auth)
    assert manual.status_code == 200
    # Download without passphrase stays a plain zip (explicit choice);
    # the automatic destination copy is data-key encrypted.
    assert not is_encrypted_backup(manual.content)
    saved = Path(manual.headers["x-backup-saved-to"])
    assert saved.name.endswith(".zip.enc")
    assert backup_encryption_kind(saved.read_bytes()) == "data-key"


def test_write_verified_backup_encrypted(client, auth, tmp_path):
    _sensitive_employee(client, auth)
    with SessionLocal() as session:
        written = write_verified_backup(tmp_path / "auto.zip", session=session)
    assert written.name == "auto.zip.enc"
    payload = written.read_bytes()
    assert CNIC.encode() not in payload
    verify_backup_bytes(decrypt_backup(payload, None))


def test_data_key_backup_wrong_key_rejected(client, auth, monkeypatch):
    payload = encrypt_backup_with_data_key(b"inner-zip-bytes")
    monkeypatch.setattr(encryption, "get_data_key", lambda settings=None: b"\x01" * 32)
    with pytest.raises(BackupError, match="data key"):
        decrypt_backup(payload, None)


# ------------------------------------------------------- item 4: throttling


def test_throttle_per_username_and_global(client, auth):
    with SessionLocal() as session:
        for _ in range(login_throttle.MAX_FAILURES_PER_USERNAME):
            login_throttle.record_failure(session, "Admin")
        session.commit()
        assert login_throttle.is_throttled(session, "admin")
        assert not login_throttle.is_throttled(session, "someone-else")
        session.rollback()

    with SessionLocal() as session:
        session.query(LoginAttempt).delete()
        # Rotating usernames: 3 failures each across 10 usernames.
        for index in range(10):
            for _ in range(3):
                login_throttle.record_failure(session, f"user{index}")
        session.commit()
        assert login_throttle.is_throttled(session, "never-seen")
        session.query(LoginAttempt).delete()
        session.commit()


def test_throttle_cleanup_expired_and_persistence(client, auth):
    with SessionLocal() as session:
        old = utcnow() - timedelta(minutes=30)
        for _ in range(15):
            session.add(LoginAttempt(username_key="admin", attempted_at=old))
        session.commit()
    # Rows persist across sessions (restart does not reset), but
    # expired ones are cleaned up and do not throttle.
    with SessionLocal() as session:
        assert session.query(LoginAttempt).count() == 15
        assert not login_throttle.is_throttled(session, "admin")
        session.commit()
        assert session.query(LoginAttempt).count() == 0


def test_successful_login_clears_failures(client, auth):
    for _ in range(9):
        bad = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "wrong-pass"},
        )
        assert bad.status_code == 401
    good = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "password123"},
    )
    assert good.status_code == 200
    client.cookies.clear()
    for _ in range(9):
        bad = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "wrong-pass"},
        )
        assert bad.status_code == 401
    # Counter was cleared by the success: still not throttled.
    good = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "password123"},
    )
    assert good.status_code == 200
    client.cookies.clear()


# --------------------------------------------------------- item 5: finalize


def _draft_payroll(client, auth):
    _sensitive_employee(client, auth)
    run = client.post("/api/payroll", json={"month": "2026-12"}, headers=auth)
    assert run.status_code in (200, 201), run.text
    return run.json()


def test_finalize_concurrent_exactly_one_wins(client, auth):
    from app.api.deps import DomainError
    from app.api.payroll_run_routes import FinalizeIn, finalize_payroll

    run = _draft_payroll(client, auth)
    barrier = threading.Barrier(4)
    outcomes: list[str] = []

    def attempt() -> None:
        with SessionLocal() as session:
            user = session.scalar(select(User).where(User.username == "admin"))
            barrier.wait(timeout=10)
            try:
                finalize_payroll(run["id"], FinalizeIn(confirm=True), user, session)
                outcomes.append("ok")
            except DomainError as exc:
                outcomes.append(f"domain:{exc.status}")
            except Exception as exc:  # noqa: BLE001 - recorded + asserted
                outcomes.append(f"other:{type(exc).__name__}:{exc}")

    threads = [threading.Thread(target=attempt) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert outcomes.count("ok") == 1, outcomes
    assert all(o in ("ok", "domain:409") for o in outcomes), outcomes

    with SessionLocal() as session:
        stored = session.get(PayrollRun, run["id"])
        assert stored is not None
        assert stored.status == "finalized"
        audits = session.scalars(
            select(AuditLog).where(AuditLog.action == "payroll.finalize")
        ).all()
        assert len(audits) == 1
        # Bank snapshot encrypted at rest, readable via API dict path.
        raw_bank = _raw("SELECT bank_details_snapshot FROM payroll_lines")[0][0]
        assert str(raw_bank).startswith("enc:v1:")
        raw_net = _raw("SELECT net_minor FROM payroll_lines")[0][0]
        assert str(raw_net).startswith("enc:v1:")


def test_finalize_second_call_conflicts(client, auth):
    run = _draft_payroll(client, auth)
    first = client.post(
        f"/api/payroll/{run['id']}/finalize",
        json={"confirm": True},
        headers=auth,
    )
    assert first.status_code == 200, first.text
    second = client.post(
        f"/api/payroll/{run['id']}/finalize",
        json={"confirm": True},
        headers=auth,
    )
    assert second.status_code == 409


def test_recompute_bumps_version_and_stale_claim_fails(client, auth):
    from app.api.deps import DomainError
    from app.api.payroll_run_routes import _claim_draft_mutation

    run = _draft_payroll(client, auth)
    with SessionLocal() as session:
        stale = session.get(PayrollRun, run["id"])
        assert stale is not None
        stale_version = stale.version
    recomputed = client.post(
        f"/api/payroll/{run['id']}/recompute", json={}, headers=auth
    )
    assert recomputed.status_code == 200, recomputed.text
    with SessionLocal() as session:
        current = session.get(PayrollRun, run["id"])
        assert current is not None
        assert current.version == stale_version + 1
        # A claim based on the stale version must fail.
        current.version = stale_version  # simulate stale reader
        with pytest.raises(DomainError):
            _claim_draft_mutation(session, current)


# ------------------------------------------------------- item 6: permissions


@POSIX_ONLY
def test_data_dirs_and_files_private(tmp_path):
    settings = Settings(data_dir=tmp_path / "data")
    paths = ensure_data_dirs(settings)
    for path in paths.values():
        assert stat.S_IMODE(path.stat().st_mode) == 0o700, path
    # Pre-existing loose dir/file are healed.
    loose = tmp_path / "loose"
    loose.mkdir(mode=0o755)
    os.chmod(loose, 0o755)
    ensure_data_dirs(Settings(data_dir=loose))
    assert stat.S_IMODE(loose.stat().st_mode) == 0o700

    target = tmp_path / "secret.bin"
    target.write_bytes(b"old")
    os.chmod(target, 0o644)
    write_private_bytes(target, b"new")
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert target.read_bytes() == b"new"

    config = tmp_path / "cfg" / "config.json"
    write_config_file({"data_dir": "/tmp/x"}, config)
    assert stat.S_IMODE(config.stat().st_mode) == 0o600
    assert stat.S_IMODE(config.parent.stat().st_mode) == 0o700


@POSIX_ONLY
def test_database_file_private(client, auth):
    _sensitive_employee(client, auth)
    assert stat.S_IMODE(db_path().stat().st_mode) == 0o600


def test_windows_acl_path(monkeypatch, tmp_path):
    """icacls invocation shape (cannot run on this Linux machine)."""
    calls = []

    class Result:
        returncode = 0

    def fake_run(args, **kwargs):
        calls.append(args)
        return Result()

    monkeypatch.setattr(fsperms, "_IS_WINDOWS", True)
    monkeypatch.setattr(fsperms.shutil, "which", lambda name: "icacls.exe")
    monkeypatch.setattr(fsperms.subprocess, "run", fake_run)
    monkeypatch.setenv("USERNAME", "ahmad")
    target = tmp_path / "data"
    target.mkdir()
    assert fsperms.restrict_dir(target) is True
    assert calls[0][1:] == [
        str(target),
        "/inheritance:r",
        "/grant:r",
        "ahmad:(OI)(CI)F",
    ]
    file_target = tmp_path / "f.bin"
    file_target.write_bytes(b"x")
    assert fsperms.restrict_file(file_target) is True
    assert calls[1][-1] == "ahmad:F"

    # Failure is reported, not raised.
    monkeypatch.setattr(fsperms.shutil, "which", lambda name: None)
    assert fsperms.restrict_file(file_target) is False


# ------------------------------------------------------------ item 7: logs


def test_rotating_file_handler(tmp_path, monkeypatch):
    from app import main

    logger = logging.getLogger("syftnex")
    original = list(logger.handlers)
    original_level = logger.level
    logger.setLevel(logging.INFO)  # other tests may raise the level
    logger.disabled = False
    for handler in original:
        logger.removeHandler(handler)
    monkeypatch.setattr(main, "logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(main, "LOG_MAX_BYTES", 300)
    monkeypatch.setattr(main, "LOG_BACKUP_COUNT", 3)
    try:
        main._setup_file_logging()
        handlers = [
            h
            for h in logger.handlers
            if isinstance(h, logging.handlers.RotatingFileHandler)
        ]
        assert len(handlers) == 1
        assert handlers[0].maxBytes == 300
        assert handlers[0].backupCount == 3
        for index in range(50):
            logger.info("rotation probe line %s %s", index, "x" * 40)
        handlers[0].flush()
        assert (tmp_path / "logs" / "app.log").exists()
        assert (tmp_path / "logs" / "app.log.1").exists()  # rotated
        if sys.platform != "win32":
            mode = stat.S_IMODE((tmp_path / "logs" / "app.log").stat().st_mode)
            assert mode == 0o600
            assert stat.S_IMODE((tmp_path / "logs").stat().st_mode) == 0o700
    finally:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()
        for handler in original:
            logger.addHandler(handler)
        logger.setLevel(original_level)
