"""Restrictive filesystem permissions for customer data (item 6).

POSIX (Linux/macOS): data directories are ``0700`` and data files
``0600``; a process umask of ``077`` is set at startup so files
SQLite/the logger create themselves (database, ``-wal``/``-shm``,
rotated logs) are private from birth.

Windows has no POSIX modes. The equivalent is an ACL granting only
the current user access, applied with ``icacls`` (inheritance
removed). That path is best-effort and guarded: if ``icacls`` is
missing/fails, or the username cannot be determined safely, a
warning is logged and ``False`` returned instead of crashing the
app — the data directory then keeps whatever ACL it inherited
(typically the per-user profile ACL). This path cannot be exercised
on the Linux build/test machine; see docs/SECURITY.md.
"""

import getpass
import logging
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger("syftnex")

DIR_MODE = 0o700
FILE_MODE = 0o600
_IS_WINDOWS = sys.platform == "win32"
# icacls principal: plain account names only, never shell/ACL syntax.
_SAFE_USERNAME = re.compile(r"^[A-Za-z0-9._\- ]+$")


def apply_private_umask() -> None:
    """POSIX: new files/dirs private by default. No-op on Windows."""
    if not _IS_WINDOWS:
        os.umask(0o077)


def _windows_acl(path: Path, *, is_dir: bool) -> bool:
    """Grant only the current user full control via icacls."""
    icacls = shutil.which("icacls")
    username = os.environ.get("USERNAME") or ""
    if not username:
        try:
            username = getpass.getuser()
        except Exception:  # noqa: BLE001 - ACL is best-effort
            username = ""
    if not icacls or not _SAFE_USERNAME.match(username):
        logger.warning(
            "Could not restrict ACL on %s (icacls/username unavailable); "
            "it keeps its inherited Windows ACL",
            path,
        )
        return False
    grant = f"{username}:(OI)(CI)F" if is_dir else f"{username}:F"
    try:
        result = subprocess.run(
            [icacls, str(path), "/inheritance:r", "/grant:r", grant],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("icacls failed for %s: %s", path, exc)
        return False
    if result.returncode != 0:
        logger.warning(
            "icacls could not restrict %s (exit %s); it keeps its "
            "inherited Windows ACL",
            path,
            result.returncode,
        )
        return False
    return True


def restrict_dir(path: Path) -> bool:
    """Make an existing directory private (0700 / user-only ACL)."""
    if _IS_WINDOWS:
        return _windows_acl(path, is_dir=True)
    try:
        os.chmod(path, DIR_MODE)
    except OSError as exc:
        logger.warning("Could not chmod 0700 %s: %s", path, exc)
        return False
    return True


def restrict_file(path: Path) -> bool:
    """Make an existing file private (0600 / user-only ACL)."""
    if _IS_WINDOWS:
        return _windows_acl(path, is_dir=False)
    try:
        os.chmod(path, FILE_MODE)
    except OSError as exc:
        logger.warning("Could not chmod 0600 %s: %s", path, exc)
        return False
    return True


def ensure_private_dir(path: Path) -> Path:
    """Create ``path`` (and parents) and restrict it to the owner.

    Only ``path`` itself is restricted; pre-existing parents (which
    may be shared/user-chosen) are left alone.
    """
    path.mkdir(parents=True, exist_ok=True)
    restrict_dir(path)
    return path


def write_private_bytes(path: Path, data: bytes) -> Path:
    """Write ``data`` to ``path`` with owner-only permissions.

    POSIX: created via ``os.open`` with mode 0600 so the file is
    never briefly world-readable, and re-chmodded in case it already
    existed with looser permissions. Windows: written, then ACL
    restricted (best-effort, see module docstring).
    """
    if _IS_WINDOWS:
        path.write_bytes(data)
        restrict_file(path)
        return path
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, FILE_MODE)
    try:
        os.fchmod(fd, FILE_MODE)
        with os.fdopen(fd, "wb") as handle:
            fd = -1
            handle.write(data)
    finally:
        if fd >= 0:
            os.close(fd)
    return path


def write_private_text(path: Path, text: str) -> Path:
    return write_private_bytes(path, text.encode("utf-8"))
