# PyInstaller spec for the backend sidecar (onefile).
# Build via desktop/scripts/prepare.mjs, or manually from desktop/:
#   <backend-venv-python> -m PyInstaller --noconfirm hrpayroll-backend.spec
# Output: dist/hrpayroll-backend[.exe]; prepare.mjs copies it to
# src-tauri/binaries/hrpayroll-backend-<target-triple>[.exe] for Tauri.
import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
FRONTEND_DIST = os.path.join(ROOT, "frontend", "dist")
if not os.path.isfile(os.path.join(FRONTEND_DIST, "index.html")):
    raise SystemExit(
        "frontend/dist/index.html missing — build the frontend first "
        "(cd frontend && npm run build), or run desktop/scripts/prepare.mjs"
    )

hiddenimports = (
    collect_submodules("uvicorn")
    + collect_submodules("app")
    # OS credential store for the data-encryption key: backends are
    # discovered dynamically, so collect them explicitly. The app
    # falls back to a 0600 key file when no backend works.
    + collect_submodules("keyring")
    + ["tzdata"]
    + [
        "sqlalchemy.dialects.sqlite",
        "sqlalchemy.pool",
        "email_validator",  # pydantic optional, harmless if absent at runtime
    ]
)

a = Analysis(
    [os.path.join(SPECPATH, "backend_entry.py")],
    pathex=[os.path.join(ROOT, "backend")],
    binaries=[],
    # React build served by the backend (same-origin /api requirement).
    datas=collect_data_files("tzdata")
    + [(FRONTEND_DIST, "frontend-dist"),
           (os.path.join(ROOT, "backend", "app", "assets"), "app/assets")],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Dev/test tooling that may live in the backend venv; never shipped.
        "playwright",
        "pytest",
        "ruff",
        "tkinter",
        "matplotlib",
        "IPython",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="hrpayroll-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # UPX triggers antivirus false positives; keep the binary plain
    upx_exclude=[],
    runtime_tmpdir=None,
    # No console window on Windows when the shell spawns the sidecar.
    # backend_entry.py redirects missing stdout/stderr to a log file.
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
