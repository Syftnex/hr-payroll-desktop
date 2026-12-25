# Desktop packaging — Tauri shell + Python sidecar

Implements FR-INS-001..007 (`docs/FRD.md`): one installer per OS, no Python /
Node / browser / database server needed by the customer, loopback-only
backend, health-checked startup with recovery UI, backend stopped on close,
single instance, normal desktop/app-menu launch (no localhost URL typing).

## How it works

```text
Syftnex HR & Payroll (Tauri v2 shell, src-tauri/)
  │  single-instance: 2nd launch only focuses the window
  │  splash page (ui/index.html) shown while starting
  ├─ spawns sidecar  binaries/hrpayroll-backend-<target-triple>[.exe]
  │    PyInstaller onefile of backend/ + frontend/dist (backend_entry.py)
  │    env: HRPAYROLL_HOST=127.0.0.1, HRPAYROLL_PORT=<free loopback port>,
  │         HRPAYROLL_DATA_DIR=<per-user app data>/data,
  │         HRPAYROLL_DATABASE_URL=sqlite:///<data>/hr_payroll.db,
  │         HRPAYROLL_HEALTH_NONCE=<fresh 256-bit nonce, per attempt>
  ├─ polls GET /health (up to 25 s, up to 3 attempts on fresh ports) and
  │  requires it to echo the nonce — the shell never sends the nonce, so a
  │  local process that wins the free-port race cannot reflect it and
  │  spoof the login page; a bind failure just retries on a fresh port.
  │  The health response read is capped at 16 KiB.
  ├─ navigates window to http://127.0.0.1:<port>/  → React app
  └─ on window close / quit: kills the sidecar
```

Why the React app is served by the backend instead of Tauri's `tauri://`
origin: the frontend calls same-origin `/api/...`
(`frontend/src/services/api.ts`). Serving `frontend/dist` from the sidecar
keeps that contract with **zero frontend changes**. Tauri's `frontendDist`
is therefore `desktop/ui/` — only the splash/recovery page. If the backend
fails to start (or dies mid-session) the window returns to that page with
Retry / Open logs folder / Quit, and a native error dialog offers
Retry/Quit. Data is never touched by a failed start.

`backend_entry.py` is the only packaging-specific Python file; backend app
code and frontend `src/` are untouched. It mounts the bundled
`frontend-dist/` (in a dev checkout `app.main` already mounts
`../frontend/dist`), defaults the data dir for standalone runs, and
redirects missing stdout/stderr (windowed Windows build) to
`data/logs/backend-stdout.log`. Sidecar stdout/stderr captured by the shell
is appended to the same log file. The log is bounded: lines are truncated
at 8 KiB and the file rotates to `backend-stdout.log.1` at 5 MiB (one
backup; the shell rotates for captured output, `backend_entry.py` rotates
at startup for the windowed-Windows direct-write path).

Shell trust boundary: `withGlobalTauri` is false and the splash page
(`ui/index.html` + external `splash.js`/`splash.css`, no inline script or
style) invokes only the four app commands granted in
`src-tauri/capabilities/default.json` (declared in the ACL manifest in
`src-tauri/build.rs`; no `core:default`, no remote URLs, so the backend
origin gets no IPC access). The CSP in `tauri.conf.json` has no script
`unsafe-inline` and no `127.0.0.1:*` wildcard: `'self'` is the splash
origin on the splash page and exactly the sidecar origin once the React
app loads, so `connect-src 'self' ipc: http://ipc.localhost` restricts
connections to the sidecar (plus Tauri IPC). The one inline script in the
built frontend (theme bootstrap) is hash-pinned in `script-src`;
`prepare.mjs` fails the build if that hash goes stale. Style
`unsafe-inline` remains because the React/`@syftnex/ui` UI uses inline
style attributes and injects a style element — removing it needs frontend
changes, not shell changes.

## Data locations (FR-INS-003)

| OS | Data dir |
| --- | --- |
| Linux | `~/.local/share/com.syftnex.hrpayroll/data` |
| Windows | `%APPDATA%\com.syftnex.hrpayroll\data` |

Inside: `hr_payroll.db`, `files/`, `backups/`, `logs/` (`app.log`,
`backend-stdout.log`). Never inside the install folder, so upgrades and
uninstalls do not delete customer data.

## Build

Prereqs: Rust stable, Node ≥ 20, Python 3.12 backend venv
(`backend/.venv`, see root README), plus on Linux:
`libwebkit2gtk-4.1-dev libgtk-3-dev libayatana-appindicator3-dev
librsvg2-dev libxdo-dev patchelf file`; on Windows: MSVC C++ Build Tools
(WebView2 is bootstrapped by the installers if missing).

```sh
# Linux (.deb + .AppImage) — installs a .desktop entry (app menu / shortcut)
desktop/scripts/build-linux.sh

# Windows (NSIS .exe + .msi) — Start-menu folder "Syftnex" + desktop shortcut
powershell -File desktop/scripts/build-windows.ps1

# Dev run (builds frontend + sidecar first via beforeDevCommand)
cd desktop && npm ci && npm run dev
```

`tauri build` runs `scripts/prepare.mjs` first (`beforeBuildCommand`):
builds `frontend/dist`, builds the PyInstaller sidecar
(`hrpayroll-backend.spec`, onefile, no UPX, no console window on Windows),
and copies it to `src-tauri/binaries/hrpayroll-backend-<triple>[.exe]`.
Speed-ups: `SKIP_FRONTEND_BUILD=1`, `SKIP_SIDECAR_BUILD=1` (reuses existing
sidecar), `HRPAYROLL_PYTHON=/path/to/python`. Reproducibility: frontend
deps install with `npm ci` (lockfile-exact); PyInstaller is pinned exactly
in `desktop/requirements-build.txt` and `prepare.mjs` installs that pin if
the Python has a different version.

Outputs: `desktop/src-tauri/target/release/bundle/{deb,appimage,nsis,msi}/`.

Installer choices in `src-tauri/tauri.conf.json`: NSIS per-user install
(no admin prompt), WebView2 download bootstrapper, MSI en-US; the .deb
declares its WebKitGTK/GTK dependencies automatically. On machines without
FUSE (some VMs/containers) AppImage bundling needs
`APPIMAGE_EXTRACT_AND_RUN=1` so the linuxdeploy AppImage can run, and
`build-linux.sh` normalises `umask 022` because appimagetool rejects
AppDir files other users cannot read (if reusing a `target/` built under a
restrictive umask, `chmod -R a+rX desktop/src-tauri/target/release` first).
Code signing is **not** configured — unsigned Windows installers will show
SmartScreen warnings until a certificate is added
(`bundle.windows.certificateThumbprint` / CI signing step).

## CI

`.github/workflows/desktop.yml` builds Linux (ubuntu-22.04) and Windows
installers on manual dispatch or `v*` tags and uploads them as run
artifacts. Fresh clones lack the git-ignored `frontend/vendor/*.tgz`
tarballs: CI either needs those files provided or a `NODE_AUTH_TOKEN`
secret (`read:packages`) — the workflow rewrites the two `@syftnex/*` deps
to the GitHub Packages registry in that case.

## Icons

`src-tauri/icons/source-1024.png` is a generated placeholder mark (purple
bars); `npm run icon` regenerates the full icon set from it. Replace the
source with the official Syftnex logo artwork and re-run before release.

## Version bumps

Single source: `src-tauri/Cargo.toml` (`tauri.conf.json` omits `version`,
so Tauri uses Cargo's; `desktop/package.json` carries no version).
`prepare.mjs` fails the build if `backend/app/__init__.py` `__version__`
does not match Cargo.toml. Backend `pyproject.toml` and
`frontend/package.json` still carry their own copies — bump those too.
