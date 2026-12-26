# HR Payroll by Syftnex

Free HR Payroll desktop app for businesses — employees, attendance, leave,
payroll and payslips on a single computer. It works offline and your data
stays on your computer.

**Latest release: v0.1.8** ·
[All releases](https://github.com/Syftnex/hr-payroll-desktop/releases) ·
[Syftnex HR & Payroll](https://syftnex.com/product/hr-payroll/)

## Download

These links always download the latest release:

| Platform | Installer |
| --- | --- |
| Windows | [Setup (.exe)](https://github.com/Syftnex/hr-payroll-desktop/releases/latest/download/Syftnex.HR.Payroll_x64-setup.exe) · [MSI](https://github.com/Syftnex/hr-payroll-desktop/releases/latest/download/Syftnex.HR.Payroll_x64_en-US.msi) |
| Linux | [.deb](https://github.com/Syftnex/hr-payroll-desktop/releases/latest/download/Syftnex.HR.Payroll_amd64.deb) · [AppImage](https://github.com/Syftnex/hr-payroll-desktop/releases/latest/download/Syftnex.HR.Payroll_amd64.AppImage) |

Windows installers are not code-signed yet, so the browser or SmartScreen
may warn on first download/run. Choose **Keep** / **More info → Run anyway**
only if you downloaded the file from this repository.

## Screenshots

| Dashboard | Employees |
| --- | --- |
| ![Dashboard](docs/screenshots/dashboard.png) | ![Employees](docs/screenshots/employees.png) |

| Payroll | Attendance |
| --- | --- |
| ![Payroll](docs/screenshots/payroll.png) | ![Attendance](docs/screenshots/attendance.png) |

| Leave | Reports |
| --- | --- |
| ![Leave](docs/screenshots/leave.png) | ![Reports](docs/screenshots/reports.png) |

| Dark theme | |
| --- | --- |
| ![Dashboard in dark theme](docs/screenshots/dashboard-dark.png) | |

## Features

- Employee records with departments, job titles, salary structures and CSV
  import/export. The free edition covers **10 active employees**; archived
  employees do not count towards the limit.
- Daily attendance with corrections, holidays and monthly summaries.
- Leave categories, balances, requests and approvals. Approved paid leave
  does not deduct salary, and an attendance/leave conflict must be resolved
  before payroll can be finalized.
- Monthly payroll in six steps: review attendance, inputs, preview,
  finalize, payslips, paid. A draft that no longer matches attendance, leave
  or salary changes cannot be finalized until it is recomputed, and a
  negative net salary is blocked.
- Professional PDF payslips and reports, with a download confirmation on
  every export.
- Administrator and HR/Payroll Operator roles with a permission matrix,
  enforced by the backend. The operator can prepare payroll but cannot
  finalize it, manage users, or restore backups.
- Audit log of sign-ins and changes, in-app notifications, and light/dark
  themes with three sidebar layouts.
- Encrypted backups (manual, scheduled and pre-migration), restore with
  integrity checks, and sensitive fields encrypted at rest. See
  [`docs/SECURITY.md`](docs/SECURITY.md) for exactly what is and is not
  encrypted.
- One-click updates from GitHub Releases: the app checks on startup and
  from Settings → Updates, then downloads, installs and restarts.

Tax in the free edition is a manual deduction entered by the administrator.
Automatic tax calculation is part of the full Syftnex HR & Payroll product.

## Stack

- Desktop shell: Tauri, with a PyInstaller-packaged Python sidecar.
- Backend: Python, FastAPI, SQLAlchemy, Alembic, SQLite. It binds to
  loopback only and is never exposed to the network.
- Frontend: React, Vite, TypeScript (strict), `@syftnex/ui` and
  `@syftnex/tokens`.

## Development

```sh
cp .env.example .env        # optional local overrides; never commit .env

# Backend
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'

# Frontend
cd ../frontend
npm install
```

`@syftnex/ui` and `@syftnex/tokens` are private Syftnex packages. In this
repository they are pinned as local tarballs in `frontend/vendor/`
(git-ignored). CI installs them from GitHub Packages using the
`SYFTNEX_PACKAGES_TOKEN` repository secret; a fresh clone needs the
tarballs in `frontend/vendor/` or an equivalent registry install before
`npm install` succeeds. Never commit a token or an `.npmrc` containing one.

Run both parts for development:

```sh
# Terminal 1 — backend on http://127.0.0.1:8765
cd backend && .venv/bin/python -m app.main

# Terminal 2 — frontend on http://127.0.0.1:5173
cd frontend && npm run dev
```

Optional demo data (fictional company, never runs automatically, refuses
if employees already exist):

```sh
cd backend && .venv/bin/python -m app.seed_demo --confirm
```

Demo logins: `admin` / `demo-admin-password` and `operator` /
`demo-operator-password`, for local evaluation only.

## Verify

```sh
cd backend
.venv/bin/ruff format --check app tests alembic
.venv/bin/ruff check app tests alembic
.venv/bin/python -m mypy
.venv/bin/python -m pytest

cd ../frontend
npm run typecheck
npm run lint
npm run format:check
npm test
npm run build
```

## Releases

Pushing a version tag (`v*`) runs the tests, builds the Windows and Linux
installers, signs the update artifacts and publishes a GitHub Release with
a `latest.json` update manifest. Installer file names carry no version, so
the `releases/latest/download/` links above keep working. Small changes are
committed without a release; a release is cut when a fix is ready for users.

## Documentation

- [`docs/FRD.md`](docs/FRD.md) — product scope
- [`docs/FR_AUDIT.md`](docs/FR_AUDIT.md) — requirement audit
- [`docs/API_CONTRACT.md`](docs/API_CONTRACT.md) — API contract
- [`docs/SECURITY.md`](docs/SECURITY.md) — security model and its limits

## Licence

Free to use under the proprietary **HR Payroll — Free Use Licence** in
[`LICENSE.md`](LICENSE.md): install and use it free of charge for your own
business or personal payroll; do not sell, redistribute or modify it, remove
the "Powered by Syftnex" notice, or circumvent the free edition's limits.
The software is provided "as is", without warranty — you are responsible for
verifying payroll calculations, statutory obligations and backups.

Third-party components keep their own licences. `@syftnex/ui` and
`@syftnex/tokens` are proprietary Syftnex packages included only as part of
this application; the Inter and Plus Jakarta Sans fonts are under the SIL
Open Font License 1.1.

For the full Syftnex HR & Payroll product, see
<https://syftnex.com/product/hr-payroll/>.
