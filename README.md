# Syftnex HR Payroll

Free HR Payroll — single-computer, offline-first desktop app (see `docs/FRD.md`).
**Status: v1 built — Tauri desktop shell + PyInstaller sidecar (`desktop/`);
Linux .deb/AppImage built, Windows NSIS/MSI config + CI ready (not yet
built on Windows). FR audit: `docs/FR_AUDIT.md` (60/63 Done, 3 Partial);
`@syftnex/ui@1.0.0` + `@syftnex/tokens@1.0.0` are installed** from local
tarballs in `frontend/vendor/` (git-ignored; fetched from GitHub Packages).

## Screenshots

![Dashboard](docs/screenshots/dashboard.png)

![Employees](docs/screenshots/employees.png)

![Payroll](docs/screenshots/payroll.png)

![Dashboard dark theme](docs/screenshots/dashboard-dark.png)

## Stack

- Backend: Python 3.11+ (developed on 3.12), FastAPI, SQLAlchemy 2, Alembic,
  SQLite. Binds to loopback only (`127.0.0.1:8765`); never exposed to the LAN.
- Frontend: React 19, Vite 7, TypeScript strict, `@syftnex/ui` + `@syftnex/tokens`.

## Layout

```text
backend/    FastAPI app (app/), tests, Alembic migrations, ruff/pytest config
frontend/   React+Vite app (src/)
docs/       FRD.md, FR_AUDIT.md, API_CONTRACT.md, SECURITY.md
data/       local SQLite + files at runtime (git-ignored, never commit)
```

## Setup

```sh
cp .env.example .env        # optional local overrides; never commit .env

# Backend
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
# exact resolved versions: requirements.lock.txt

# Frontend
cd ../frontend
npm install                 # package-lock.json is committed
```

> **`@syftnex/ui` / `@syftnex/tokens` install note:** `frontend/package.json`
> pins these two private packages as local tarballs
> (`file:vendor/ui-1.0.0.tgz`, `file:vendor/tokens-1.0.0.tgz`). The
> `frontend/vendor/` tarballs are git-ignored and are **not** included in
> the code ZIP, so a fresh copy must either (a) place the two tarballs in
> `frontend/vendor/`, then run `npm install`, or (b) install them from
> GitHub Packages with a token that has `read:packages`:
>
> ```sh
> cd frontend
> export NODE_AUTH_TOKEN=<your GitHub token with read:packages>
> printf '@syftnex:registry=https://npm.pkg.github.com\n//npm.pkg.github.com/:_authToken=${NODE_AUTH_TOKEN}\n' > .npmrc
> npm pkg set dependencies.@syftnex/ui=1.0.0 dependencies.@syftnex/tokens=1.0.0
> npm install
> ```
>
> Never commit `.npmrc` or the token (`.npmrc` is git-ignored). Option (b)
> rewrites the two `file:vendor/...` dependencies in `package.json` /
> `package-lock.json` to the registry versions — that is expected; it is
> the same rewrite CI does in `.github/workflows/desktop.yml`.

## Run (development)

```sh
# Terminal 1 — backend on http://127.0.0.1:8765
# (python -m app.main calls uvicorn.run with the configured loopback
#  host/port; the explicit uvicorn form below is equivalent)
cd backend && .venv/bin/python -m app.main
# equivalent: .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8765
curl http://127.0.0.1:8765/health

# Terminal 2 — frontend on http://127.0.0.1:5173
cd frontend && npm run dev
```

### Optional: seed demo data

Never runs automatically. On a fresh installation (it refuses if
employees already exist) this creates the demo admin/operator users and
fictional demo employees, attendance, leave and payroll:

```sh
cd backend && .venv/bin/python -m app.seed_demo --confirm
```

Demo logins: `admin` / `demo-admin-password` and `operator` /
`demo-operator-password` (also documented in `backend/app/seed_demo.py`).
These are published demo credentials for local evaluation only — do not
use a seeded database for real data.

## Verify

```sh
cd backend
.venv/bin/ruff format --check app tests alembic
.venv/bin/ruff check app tests alembic
.venv/bin/python -m mypy
.venv/bin/python -m pytest
# Coverage (branch, config + fail-under in backend/pyproject.toml;
# measured 80.4% total on 2026-12-24, seed_demo included at 0%):
.venv/bin/python -m pytest --cov --cov-report=term-missing

cd ../frontend
npm run typecheck
npm run lint
npm run format:check
npm test
npm run build
```

## Local data, backup, updates (FR-INS-003, FR-DATA-*, FR-UPD-*)

Data directory (default `data/`, override `HRPAYROLL_DATA_DIR`; the setup
wizard can choose an absolute path — a different choice is written to
`~/.config/syftnex-hr-payroll/config.json` (override
`HRPAYROLL_CONFIG_FILE`), the just-created database/files are copied
there, and it applies on next launch with `restart_required: true`):

```text
data/
  hr_payroll.db   SQLite database
  files/          uploaded files/documents (company logo)
  backups/        safety + pre-migration/pre-update backups
  logs/app.log    application log
  updates/        staged signed-update payloads
```

- Full backup (admin): `POST /api/backup` downloads a zip with the
  database, everything under `data/files`, and `manifest.json` SHA-256
  checksums. Optional JSON `{"passphrase": "..."}` encrypts it
  (AES-256-GCM, scrypt KDF; passphrase never stored, not recoverable).
  Without a passphrase the downloaded zip contains readable sensitive
  data — store it accordingly (docs/SECURITY.md).
  Restore validates checksums/integrity and rejects path-traversal
  members before touching current data, after a safety backup.
- Prompted/scheduled backup: `GET /api/backup/status` reports
  `last_backup_at`/`backup_due`; `PUT /api/backup/config` (admin) sets
  interval days, enabled, and an external destination folder. Manual
  backups also copy to that folder; `POST /api/backup/scheduled`
  writes there when due (for shell/OS scheduler/frontend prompt).
  Scheduled/destination/safety/pre-migration/pre-update copies are
  encrypted with the installation data key (OS credential store via
  keyring, else a 0600 key file); sensitive database columns are
  AES-256-GCM encrypted at rest. See docs/SECURITY.md for exactly
  what is/is not encrypted and the recovery implications.
- Roles & permissions (System > Roles & permissions): administrator
  (everything) and HR/Payroll operator (employees/attendance/leave/
  payroll preparation/reports by default; no configuration, backup,
  payroll finalization/payment, or user management). An administrator
  can grant/revoke individual capabilities per role in the
  PermissionMatrix; overrides are stored (`role_permissions`) and
  enforced by the backend on every request (403 `forbidden`,
  default-deny). Core administrator permissions (user/role
  management, full audit log, backup restore, updates) are locked on
  for administrators, and user/role management, restore and updates
  cannot be granted to the operator role.
- Audit log (System > Audit log): append-only record of sign-ins
  (including failures) and changes — employees, attendance
  corrections, leave decisions, payroll, backups/restore, settings,
  users, permission changes, updates, notification reads — with
  actor, action, entity, summary and UTC timestamp. Administrators
  see the full log; operators see only their own entries unless
  granted “View the full audit log”.
- Migrations: `cd backend && .venv/bin/python -m app.migrate` creates
  and verifies a full backup in `data/backups/` before
  `alembic upgrade head`, and aborts without migrating if the backup
  fails. Migration failure preserves data and the backup.
- Signed manual updates: package zip = `manifest.json` +
  `manifest.sig` (Ed25519 over the manifest bytes) + payload files
  with SHA-256 in the manifest. Set `HRPAYROLL_UPDATE_PUBLIC_KEY`
  (hex/base64 32-byte Ed25519 public key; no key is bundled in the
  repo — unset means updates are refused). `POST /api/update/verify`
  checks a package; `POST /api/update/apply` (admin, confirm) verifies,
  takes a verified pre-update backup, stages payload to
  `data/updates/<version>/`, runs migrations, and reports
  `restart_required` — the desktop shell/installer replaces program
  files. Normal use never depends on an update service.

## Pending

- Fresh clones need the vendor tarballs (or `NODE_AUTH_TOKEN` with
  `read:packages` and registry install) before `npm install` succeeds.
- Windows installer build + smoke test (CI: `.github/workflows/desktop.yml`),
  Windows code-signing certificate, and update-signing key provisioning —
  see "Honest remaining gaps" in `docs/FR_AUDIT.md`. Dev run via ./run.sh
  on loopback still works. See docs/API_CONTRACT.md and desktop/README.md.

## Release (GitHub Actions)

Pushing a version tag builds and publishes installers automatically
(`.github/workflows/release.yml`): tests run first, then Windows
(NSIS `.exe` + `.msi`) and Linux (`.deb` + `.AppImage`) installers are
built and attached to a GitHub Release for that tag. Users download the
installer from the repository's **Releases** page; nobody needs the source
or the private UI package.

One-time setup — the private `@syftnex/ui` / `@syftnex/tokens` packages
are installed in CI from GitHub Packages, which needs a token:

1. GitHub → Settings → Developer settings → Personal access tokens →
   **Tokens (classic)** → Generate new token, scope **`read:packages`**
   only.
2. Repository → Settings → Secrets and variables → Actions →
   **New repository secret**: name `SYFTNEX_PACKAGES_TOKEN`, value = the
   token. Never commit the token or an `.npmrc` containing it.

Then release by tagging:

```sh
git tag v0.1.0
git push origin v0.1.0
```

Windows installers are currently unsigned, so SmartScreen shows a warning
on first run ("More info" → "Run anyway") until a code-signing certificate
is provisioned.

## Licence

HR Payroll is free to use under the proprietary **HR Payroll — Free Use
Licence** in [`LICENSE.md`](LICENSE.md). In short: you may install and use it free
of charge for your own business or personal payroll, but you may not sell,
redistribute or modify it, remove the "Powered by Syftnex" notice, or
circumvent the free edition's limits. The software is provided "as is",
without warranty — you are responsible for verifying payroll calculations,
statutory obligations and backups.

Third-party components keep their own licences: `@syftnex/ui` and
`@syftnex/tokens` are proprietary Syftnex packages included only as part of
this application, and the Inter and Plus Jakarta Sans fonts are under the
SIL Open Font License 1.1 (see `frontend/public/inter-OFL.txt` and
`frontend/public/plus-jakarta-sans-OFL.txt`).

The licence is consistent with the Syftnex Terms of Service
(<https://syftnex.com/terms-of-service/>), which it references.

For the full Syftnex HR & Payroll product, see
<https://syftnex.com/product/hr-payroll/>.
