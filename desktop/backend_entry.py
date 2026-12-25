"""Packaging entrypoint for the PyInstaller backend sidecar.

This is the ONLY packaging-specific Python file; backend app code is untouched.
The Tauri shell spawns the frozen binary with HRPAYROLL_* environment
variables (loopback host, free port, per-user data dir). Run standalone it
falls back to the same per-user data directory the shell would use.

The built React frontend (frontend/dist) is bundled into the frozen binary
as ``frontend-dist/`` and served by the backend itself, because the frontend
calls same-origin ``/api/...`` — it must be served from the backend origin,
not from the Tauri ``tauri://`` origin.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_IDENTIFIER = "com.syftnex.hrpayroll"
# Keep in sync with MAX_LOG_BYTES in src-tauri/src/lib.rs: the shell rotates
# backend-stdout.log for output it captures; on windowed Windows builds the
# backend writes the same file directly, so it rotates at startup here.
MAX_LOG_BYTES = 5 * 1024 * 1024


def _default_data_dir() -> Path:
    """Per-user data dir matching Tauri's app_data_dir for APP_IDENTIFIER."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / APP_IDENTIFIER / "data"


def _frontend_dist() -> Path | None:
    override = os.environ.get("HRPAYROLL_FRONTEND_DIST")
    candidates = []
    if override:
        candidates.append(Path(override))
    meipass = getattr(sys, "_MEIPASS", None)  # set by PyInstaller when frozen
    if meipass:
        candidates.append(Path(meipass) / "frontend-dist")
    # Unfrozen dev run: desktop/backend_entry.py -> ../frontend/dist
    candidates.append(Path(__file__).resolve().parent.parent / "frontend" / "dist")
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate
    return None


def _prepare_environment() -> Path:
    data_dir = Path(os.environ.get("HRPAYROLL_DATA_DIR") or _default_data_dir())
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "logs").mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("HRPAYROLL_DATA_DIR", str(data_dir))
    os.environ.setdefault(
        "HRPAYROLL_DATABASE_URL", f"sqlite:///{data_dir / 'hr_payroll.db'}"
    )
    os.environ.setdefault("HRPAYROLL_HOST", "127.0.0.1")
    os.environ.setdefault("HRPAYROLL_ENVIRONMENT", "production")
    # The sidecar must never read a stray .env from the install/current dir:
    # pydantic-settings loads env_file=".env" relative to CWD. The shell sets
    # CWD to the data dir, but pin it here too for standalone runs.
    os.chdir(data_dir)
    return data_dir


def _redirect_missing_streams(data_dir: Path) -> None:
    """Windowed (console=False) Windows builds have no stdout/stderr.

    Uvicorn/logging would fail writing to None streams, so point them at a
    log file. On Linux/macOS and console builds the streams exist and the
    Tauri shell captures them via pipes.
    """
    if sys.stdout is not None and sys.stderr is not None:
        return
    log_path = data_dir / "logs" / "backend-stdout.log"
    try:
        if log_path.stat().st_size >= MAX_LOG_BYTES:
            # One backup kept, replacing the previous (bounded ~2x cap).
            log_path.replace(log_path.with_suffix(".log.1"))
    except OSError:
        pass  # rotation is best-effort; never block startup on it
    log = open(log_path, "a", encoding="utf-8")  # noqa: SIM115
    if sys.stdout is None:
        sys.stdout = log
    if sys.stderr is None:
        sys.stderr = log


def main() -> int:
    if "--version" in sys.argv[1:]:
        # No hardcoded version here: the single source is
        # src-tauri/Cargo.toml, and prepare.mjs fails the build if
        # backend/app/__init__.py __version__ does not match it.
        try:
            from app import __version__
        except ImportError:  # unfrozen run outside the backend tree
            __version__ = "unknown"
        print(f"syftnex-hr-payroll-backend {__version__}")
        return 0

    data_dir = _prepare_environment()
    _redirect_missing_streams(data_dir)

    # Import after env is prepared: app.main initialises the DB at import.
    from app.core.config import get_settings
    from app.main import app

    # app.main already mounts ../frontend/dist in a dev checkout; in the
    # frozen binary that path does not exist, so mount the bundled copy.
    if not any(getattr(route, "name", None) == "frontend" for route in app.routes):
        dist = _frontend_dist()
        if dist is not None:
            from fastapi.staticfiles import StaticFiles

            app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
        else:
            print(
                "WARNING: frontend dist not found; serving API only",
                file=sys.stderr,
                flush=True,
            )

    settings = get_settings()
    import uvicorn

    print(
        f"syftnex-hr-payroll-backend listening on "
        f"http://{settings.host}:{settings.port} data_dir={data_dir}",
        flush=True,
    )
    uvicorn.run(
        app,
        host=settings.host,  # loopback only, enforced by Settings validator
        port=settings.port,
        access_log=False,  # local single-user app; keep logs free of URLs
        server_header=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
