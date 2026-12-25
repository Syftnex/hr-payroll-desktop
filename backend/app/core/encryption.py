"""Application-level encryption of sensitive columns + auto backups.

Why not SQLCipher (evaluated, item 1): there is no SQLCipher driver
in the locked environment, and shipping one means a new native
binary wheel (``sqlcipher3``) inside the PyInstaller onefile sidecar
for every target OS, replacing every raw ``sqlite3`` connection
(backup verification, migration stamping, restore checks) with the
SQLCipher DB-API, and reworking backup/restore/migration around an
encrypted database file that plain SQLite tooling can no longer
inspect. That packaging risk could not be verified for the Windows
build from here. Instead, sensitive columns are encrypted with
AES-256-GCM at the application layer (SQLAlchemy ``TypeDecorator``,
see ``app.db.encrypted_types``) and automatic backups are encrypted
whole with the same key. What this does and does not protect is
documented honestly in docs/SECURITY.md — notably, non-sensitive
columns (names, codes, dates, attendance) remain readable in the
database file.

Key management (one 32-byte data key per installation):

1. ``HRPAYROLL_DATA_KEY`` environment variable, if set (operator
   managed; base64 or hex).
2. OS credential store via ``keyring`` when available (Windows
   Credential Manager, macOS Keychain, Linux Secret Service). The
   entry is named by a random key id kept in ``data/.key-id`` (not
   secret) so several installations/data directories on one machine
   do not share a key.
3. Fallback: ``data/.data-key`` file, mode 0600 inside the 0700
   data directory. This protects against a leaked database/backup
   file on its own, not against theft of the whole data directory.

Fail-closed rules: if a key id exists but the key cannot be found in
the OS store and no key file exists, or a key file is malformed,
``EncryptionKeyError`` is raised — a fresh key is never silently
generated over existing encrypted data. Losing the key makes
encrypted columns and automatic backups unrecoverable; the manual
passphrase backup is the portable recovery path (its database copy
is stored with columns decrypted, then passphrase-encrypted whole).
"""

import base64
import binascii
import logging
import os
import secrets
import threading
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import Settings, get_settings
from app.core.fsperms import ensure_private_dir, restrict_file, write_private_bytes

logger = logging.getLogger("syftnex")

KEYRING_SERVICE = "syftnex-hr-payroll"
KEY_FILE_NAME = ".data-key"
KEY_ID_FILE_NAME = ".key-id"
_PREFIX = "enc:v1:"
_NONCE_BYTES = 12
_KEY_BYTES = 32

_lock = threading.Lock()
_cached: tuple[tuple[str, str, str], bytes] | None = None


class EncryptionKeyError(RuntimeError):
    """The data key is missing/malformed; refusing to guess."""


class DecryptionError(RuntimeError):
    """Ciphertext failed authentication (wrong key or tampering)."""


def _decode_key(raw: str, source: str) -> bytes:
    text = raw.strip()
    for decoder in (
        lambda value: base64.b64decode(value, validate=True),
        lambda value: base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)),
        bytes.fromhex,
    ):
        try:
            key = decoder(text)
        except (ValueError, binascii.Error):
            continue
        if len(key) == _KEY_BYTES:
            return key
    raise EncryptionKeyError(
        f"Data key from {source} is not a valid 32-byte base64/hex key; "
        "refusing to start with a guessed key"
    )


def _key_file(settings: Settings) -> Path:
    return Path(settings.data_dir) / KEY_FILE_NAME


def _key_id_file(settings: Settings) -> Path:
    return Path(settings.data_dir) / KEY_ID_FILE_NAME


def _read_key_file(settings: Settings) -> bytes | None:
    path = _key_file(settings)
    if not path.exists():
        return None
    restrict_file(path)  # heal looser permissions from older builds
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise EncryptionKeyError(f"Cannot read data key file {path}: {exc}") from exc
    return _decode_key(raw, f"key file {path}")


def _write_key_file(settings: Settings, key: bytes) -> None:
    ensure_private_dir(Path(settings.data_dir))
    path = _key_file(settings)
    # O_EXCL: if another process created the key first, adopt theirs
    # instead of overwriting a key data may already be encrypted with.
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return
    try:
        if os.name != "nt":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            fd = -1
            handle.write(base64.b64encode(key) + b"\n")
    finally:
        if fd >= 0:
            os.close(fd)
    restrict_file(path)  # Windows ACL path


def _keyring_module() -> object | None:
    try:
        import keyring
    except Exception:  # noqa: BLE001 - optional at runtime
        return None
    return keyring


def _keyring_get(key_id: str) -> bytes | None:
    keyring = _keyring_module()
    if keyring is None:
        return None
    try:
        stored = keyring.get_password(KEYRING_SERVICE, key_id)  # type: ignore[attr-defined]
    except Exception as exc:  # noqa: BLE001 - no backend/headless etc.
        logger.warning("OS credential store unavailable (%s)", type(exc).__name__)
        return None
    if not stored:
        return None
    return _decode_key(stored, "OS credential store")


def _keyring_set(key_id: str, key: bytes) -> bool:
    keyring = _keyring_module()
    if keyring is None:
        return False
    try:
        keyring.set_password(  # type: ignore[attr-defined]
            KEYRING_SERVICE, key_id, base64.b64encode(key).decode()
        )
    except Exception as exc:  # noqa: BLE001 - fall back to key file
        logger.warning(
            "Could not store data key in OS credential store (%s); "
            "using the 0600 key file instead",
            type(exc).__name__,
        )
        return False
    # Verify the round-trip: some backends silently drop writes.
    try:
        return _keyring_get(key_id) == key
    except EncryptionKeyError:
        return False


def _resolve_key(settings: Settings) -> bytes:
    if settings.data_key:
        return _decode_key(settings.data_key, "HRPAYROLL_DATA_KEY")

    key_from_file = _read_key_file(settings)
    if key_from_file is not None:
        return key_from_file

    key_id_path = _key_id_file(settings)
    key_id = None
    if key_id_path.exists():
        key_id = key_id_path.read_text(encoding="utf-8").strip() or None
    if key_id:
        key = _keyring_get(key_id)
        if key is not None:
            return key
        # A key id exists, so encrypted data may exist under a key we
        # cannot reach. Generating a new key would orphan it.
        raise EncryptionKeyError(
            "The data-encryption key for this installation was not found "
            "in the OS credential store and no key file exists. Restore "
            "access to the credential store, or restore a passphrase "
            "backup. A new key was NOT generated, to avoid orphaning "
            "existing encrypted data."
        )

    if settings.key_store == "keyring" and _keyring_module() is None:
        raise EncryptionKeyError(
            "HRPAYROLL_KEY_STORE=keyring but the keyring package/backend "
            "is unavailable; refusing to fall back silently"
        )

    # Fresh installation: generate once, prefer the OS store.
    key = secrets.token_bytes(_KEY_BYTES)
    if settings.key_store != "file":
        new_id = f"data-key-v1-{secrets.token_hex(8)}"
        if _keyring_set(new_id, key):
            ensure_private_dir(Path(settings.data_dir))
            write_private_bytes(key_id_path, (new_id + "\n").encode())
            logger.info("Data key stored in the OS credential store")
            return key
        if settings.key_store == "keyring":
            raise EncryptionKeyError(
                "HRPAYROLL_KEY_STORE=keyring but the OS credential store "
                "could not store the data key; refusing to fall back "
                "silently to a key file"
            )
    _write_key_file(settings, key)
    stored = _read_key_file(settings)
    if stored is None:  # pragma: no cover - write just succeeded
        raise EncryptionKeyError("Data key file could not be created")
    logger.info("Data key stored in the 0600 key file in the data directory")
    return stored


def get_data_key(settings: Settings | None = None) -> bytes:
    """The installation data key, resolved once per process/settings."""
    global _cached
    settings = settings or get_settings()
    cache_key = (
        str(Path(settings.data_dir).resolve()),
        settings.key_store,
        settings.data_key or "",
    )
    with _lock:
        if _cached is not None and _cached[0] == cache_key:
            return _cached[1]
        key = _resolve_key(settings)
        _cached = (cache_key, key)
        return key


def reset_key_cache() -> None:
    """Forget the cached key (tests, restore with a different data dir)."""
    global _cached
    with _lock:
        _cached = None


def key_source(settings: Settings | None = None) -> str:
    """Where the key lives, for diagnostics: env|keyring|file."""
    settings = settings or get_settings()
    if settings.data_key:
        return "env"
    if _key_file(settings).exists():
        return "file"
    return "keyring"


def is_encrypted(value: object) -> bool:
    return isinstance(value, str) and value.startswith(_PREFIX)


def encrypt_text(plaintext: str, context: str, key: bytes | None = None) -> str:
    """AES-256-GCM encrypt; ``context`` (table.column) is the AAD so a
    ciphertext cannot be transplanted into another column."""
    nonce = secrets.token_bytes(_NONCE_BYTES)
    ciphertext = AESGCM(key or get_data_key()).encrypt(
        nonce, plaintext.encode("utf-8"), context.encode("utf-8")
    )
    return _PREFIX + base64.urlsafe_b64encode(nonce + ciphertext).decode()


def decrypt_text(value: str, context: str, key: bytes | None = None) -> str:
    if not is_encrypted(value):
        raise DecryptionError("Value is not in enc:v1 format")
    try:
        blob = base64.urlsafe_b64decode(value[len(_PREFIX) :].encode())
        nonce, ciphertext = blob[:_NONCE_BYTES], blob[_NONCE_BYTES:]
        plaintext = AESGCM(key or get_data_key()).decrypt(
            nonce, ciphertext, context.encode("utf-8")
        )
    except (ValueError, binascii.Error, InvalidTag) as exc:
        raise DecryptionError(
            f"Could not decrypt {context}: wrong data key or the value "
            "was tampered with"
        ) from exc
    return plaintext.decode("utf-8")


def encrypt_bytes(payload: bytes, context: str, key: bytes | None = None) -> bytes:
    """Whole-payload AES-256-GCM for automatic backups.

    Returns nonce || ciphertext; the caller wraps it in the backup
    container with its header.
    """
    nonce = secrets.token_bytes(_NONCE_BYTES)
    ciphertext = AESGCM(key or get_data_key()).encrypt(
        nonce, payload, context.encode("utf-8")
    )
    return nonce + ciphertext


def decrypt_bytes(blob: bytes, context: str, key: bytes | None = None) -> bytes:
    if len(blob) <= _NONCE_BYTES:
        raise DecryptionError("Encrypted payload is too short")
    nonce, ciphertext = blob[:_NONCE_BYTES], blob[_NONCE_BYTES:]
    try:
        return AESGCM(key or get_data_key()).decrypt(
            nonce, ciphertext, context.encode("utf-8")
        )
    except (ValueError, InvalidTag) as exc:
        raise DecryptionError(
            "Could not decrypt payload: wrong data key or the file was tampered with"
        ) from exc
