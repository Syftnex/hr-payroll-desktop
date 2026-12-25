"""Local data paths (FR-INS-003).

Layout under the configured data directory (default ``./data``, set by
``HRPAYROLL_DATA_DIR``; never a temporary installation folder):

    data/
      hr_payroll.db   SQLite database (path from HRPAYROLL_DATABASE_URL)
      files/          uploaded files/documents (e.g. company logo)
      backups/        safety + pre-migration backups created by the app
      logs/           application log file (app.log)
      updates/        staged signed-update payloads
"""

from pathlib import Path

from app.core.config import Settings, get_settings
from app.core.fsperms import apply_private_umask, ensure_private_dir


def data_dir(settings: Settings | None = None) -> Path:
    return Path((settings or get_settings()).data_dir)


def files_dir(settings: Settings | None = None) -> Path:
    return data_dir(settings) / "files"


def backups_dir(settings: Settings | None = None) -> Path:
    return data_dir(settings) / "backups"


def logs_dir(settings: Settings | None = None) -> Path:
    return data_dir(settings) / "logs"


def updates_dir(settings: Settings | None = None) -> Path:
    return data_dir(settings) / "updates"


def ensure_data_dirs(settings: Settings | None = None) -> dict[str, Path]:
    """Create data/, files/, backups/, logs/ and updates/; return by name.

    Every directory is restricted to the owner (0700, or a user-only
    ACL on Windows) including pre-existing ones, and the process
    umask is tightened so database/log files are private from birth.
    """
    paths = {
        "data": data_dir(settings),
        "files": files_dir(settings),
        "backups": backups_dir(settings),
        "logs": logs_dir(settings),
        "updates": updates_dir(settings),
    }
    apply_private_umask()
    for path in paths.values():
        ensure_private_dir(path)
    return paths
