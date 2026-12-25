# FR audit — Syftnex HR Payroll

Audit date: 2026-12-23 (final integration pass). Scope: all 63 functional
requirements in `docs/FRD.md` (56 Must + 7 Should), whole product:
FastAPI backend (`backend/`), React frontend (`frontend/src/`, components
only from `@syftnex/ui`), Tauri desktop shell (`desktop/`), CI
(`.github/workflows/desktop.yml`). Standards/design compliance is audited
separately in `docs/STANDARDS_COMPLIANCE.md` (it records Fail items; this
FR audit does not override it).

## Counts

| Priority | Done | Partial | Missing | Total |
| --- | ---: | ---: | ---: | ---: |
| Must | 53 | 3 | 0 | 56 |
| Should | 7 | 0 | 0 | 7 |
| **Total** | **60** | **3** | **0** | **63** |

The 3 Partials are all release/distribution items, not missing product
behaviour: FR-INS-001, FR-INS-007, FR-UPD-001 (see "Honest remaining
gaps"). Nothing is Missing.

## Verification evidence (this pass)

| Check | Result |
| --- | --- |
| Backend tests | `backend/.venv/bin/python -m pytest -q` — **49 passed**, 1 warning (Starlette TestClient deprecation). Files: `test_api.py` (9), `test_fr_gaps.py` (13), `test_fr_should.py` (8), `test_health.py` (2), `test_payroll_calc.py` (4), `test_standards.py` (13) |
| Backend lint/format | `ruff format --check app tests alembic` — 35 files formatted; `ruff check` — all checks passed |
| Frontend typecheck | `npm run typecheck` — pass (strict TS) |
| Frontend lint/format | `npm run lint` — pass; `npm run format:check` — pass |
| Frontend build | `npm run build` — pass; JS 448.80 kB (gzip 133.84 kB), CSS 134.25 kB (gzip 21.09 kB), single chunk |
| No custom CSS | `grep -rn className frontend/src` = 0; `grep -rn "style=" frontend/src` = 0; 0 `.css` files in `frontend/src`. Only CSS imports are `@syftnex/tokens/theme.css` and `@syftnex/ui/styles.css` (`frontend/src/main.tsx`). One documented **host reset** in `frontend/index.html`: `body { margin: 0 }` — `@syftnex/ui` styles do not reset the browser's default 8px body margin, which left a white frame around the shell (measured computed margin 8px → 0px). This is a host-page reset, not component CSS |
| Screenshots | `screenshots/00`–`14` (15 PNGs, 1440×900, Playwright/Chromium): backend with demo seed (`app.seed_demo --confirm`) in an isolated data dir + built `frontend/dist`, enriched via API (attendance, approved/pending leave, finalized Dec + draft Nov payroll, operator user). Setup shot taken on the empty dir before seeding. Every screenshot visually inspected; fixes below |
| Linux installers | Built on this machine: `desktop/src-tauri/target/release/bundle/deb/Syftnex HR & Payroll_0.1.0_amd64.deb` (48 MB) and `.../appimage/Syftnex HR & Payroll_0.1.0_amd64.AppImage` (123 MB), with PyInstaller sidecar `desktop/src-tauri/binaries/hrpayroll-backend-x86_64-unknown-linux-gnu` |
| Windows installers | **Not built here** (Linux VM). NSIS + MSI targets configured in `desktop/src-tauri/tauri.conf.json`; `.github/workflows/desktop.yml` builds them on `windows-latest`. Config/CI ready, artefact unbuilt and unverified |
| Desktop GUI | Tauri shell code inspected (`desktop/src-tauri/src/lib.rs`); the GUI itself was not launched in this headless pass |

### Layout fixes from screenshot inspection (components only)

1. Host body-margin reset in `frontend/index.html` (above).
2. Setup wizard: `WorkflowStepper orientation="vertical"` — horizontal
   labels wrapped mid-word ("Admini/strator", "Curren/t") in the auth card
   (`frontend/src/features/auth/AuthPages.tsx`).
3. DataTable column `size` props so status/actions/net/payment columns are
   visible without horizontal scrolling at 1440px: Employees (Actions was
   off-screen), Leave (Status + Approve/Reject were off-screen), Payroll
   detail (Net values, Payment, Actions were off-screen). Payroll detail
   "Unpaid days" header shortened to "Unpaid" (`headerLabel` unchanged);
   it still wraps as "Unpai/d" — known cosmetic, sort icon eats the width.
4. Employees: removed the table `onExport` override and renamed the page
   header button to "Export all CSV" (backend documented CSV) to
   disambiguate from the DataTable's built-in "Export CSV" (visible rows).
   No prop exists to hide the built-in button.

Known cosmetic issues left as-is: sidebar brand name truncates to
"Syftnex HR & Payr…" (AppShell has no sidebar-width prop; full name in
footer/breadcrumbs/auth); Attendance has two search boxes (page filter +
table filter); command-palette list clips its last item until scrolled.

### Component inventory

72 distinct `@syftnex/ui` value imports across `frontend/src` (plus type
imports `NavigationEntryConfig`, `BrandingConfig`; aliases `SxGrid` etc.
counted once):

ActivityList, Alert, AppBrand, AppFooter, AppShell, AuthPage, Avatar,
Badge, Button, Checkbox, Combobox, CommandPalette, DashboardGrid,
DashboardWidget, DataTable, DatePicker, Dialog, DialogBody, DialogContent,
DialogFooter, DialogHeader, DialogTitle, Divider, Drawer, DrawerBody,
DrawerContent, DrawerDescription, DrawerFooter, DrawerHeader, DrawerTitle,
DropdownMenu, DropdownMenuContent, DropdownMenuItem,
DropdownMenuSeparator, DropdownMenuTrigger, EmptyState, ErrorState,
FieldDescription, FormField, Grid, Inline, Input, KpiCard, Label,
OrganizationLogo, PageContainer, PageHeader, PageSection, Panel, Progress,
QuickActions, SearchInput, Select, Skeleton, Spinner, Stack, StatusBadge,
SummaryTable, Switch, SyftnexMark, Tab, TabList, TabPanel, Tabs, Textarea,
ThemeProvider, ThemeSwitcher, ToastProvider, Toolbar, UserMenu,
WorkflowStepper, toast.

## Requirement table

Status key: **Done** = implemented and evidenced; **Partial** = working
core with a named release/distribution gap; **Missing** = not implemented.

### A. Installation (FR-INS)

| FR | Pri | Status | Evidence |
| --- | --- | --- | --- |
| FR-INS-001 | Must | **Partial** | Linux .deb + AppImage built here with bundled sidecar runtime (`desktop/`, bundle paths above); Windows NSIS/MSI configured (`desktop/src-tauri/tauri.conf.json`, `desktop/scripts/build-windows.ps1`) + CI (`.github/workflows/desktop.yml`) but **not built/verified on Windows** |
| FR-INS-002 | Must | Done | Setup wizard admin/company/currency PKR/timezone Asia/Karachi/working days/data-dir field (`frontend/src/features/auth/AuthPages.tsx`, screenshot 00); backend data-dir choice copied + `restart_required` (`test_fr_should.py::test_setup_data_dir_choice_next_launch`) |
| FR-INS-003 | Must | Done | `data/{hr_payroll.db,files/,backups/,logs/app.log,updates/}` created at startup, documented in README + `desktop/README.md` per-OS app-data paths, never install/temp folder (`test_fr_gaps.py::test_documented_data_dirs_created`) |
| FR-INS-004 | Must | Done | Shell spawns sidecar, polls `/health` (25 s, 3 attempts on fresh ports), navigates to React app; splash/recovery page with Retry/Open logs/Quit (`desktop/src-tauri/src/lib.rs`, `desktop/ui/index.html`). Code-inspected; GUI not launched headless |
| FR-INS-005 | Must | Done | `tauri-plugin-single-instance` (2nd launch focuses window); sidecar killed on window close/quit (`desktop/src-tauri/src/lib.rs`, `Cargo.toml`) |
| FR-INS-006 | Must | Done | Loopback-only bind; config validator rejects non-loopback host (`backend/app/core/config.py`); shell picks a free loopback port |
| FR-INS-007 | Must | **Partial** | Linux .deb installs .desktop entry (app menu) from the built package; Windows Start-menu folder "Syftnex" + desktop shortcut configured in NSIS settings but the Windows installer is not built/verified here. No localhost URL/terminal in either path |

### B. Company and authentication (FR-CMP, FR-AUTH)

| FR | Pri | Status | Evidence |
| --- | --- | --- | --- |
| FR-CMP-001 | Must | Done | One company: name/address/phone/email/currency/timezone/monthly period/working week + logo upload/serve/delete UI (`SettingsPage.tsx` Company tab + `CompanyLogo`, screenshot 10; `test_fr_gaps.py::test_company_logo_upload_serve_delete`) |
| FR-CMP-002 | Must | Done | Admin edits company; payroll currency snapshot + stored line amounts, finalized records not rewritten (`test_fr_gaps.py::test_currency_snapshot_divisor_edit_and_correction_reason`) |
| FR-AUTH-001 | Must | Done | Bearer token required for all data APIs, 401 unauthenticated (`backend/app/api/deps.py`, `test_api.py`; login screenshot 01) |
| FR-AUTH-002 | Must | Done | PBKDF2-HMAC-SHA256 600k salted hashes; tokens hashed; no plaintext in tables/logs/backups (`backend/app/core/security.py`) |
| FR-AUTH-003 | Should | Done | Logout/lock + configurable `auto_lock_minutes` with frontend inactivity timer, 0 = off (`frontend/src/app/App.tsx`, Settings Company/Edition tabs) |
| FR-AUTH-004 | Should | Done | Operator role backend-enforced (403 on config, finalize/payment, backup/restore, users, update) + admin user-management UI with last-admin/self protections and session revocation (screenshot 11; `test_fr_should.py::test_operator_permissions_backend_enforced`, `test_user_management_protections`) |

### C. Employees (FR-EMP)

| FR | Pri | Status | Evidence |
| --- | --- | --- | --- |
| FR-EMP-001 | Must | Done | CRUD/search/filter/archive API + UI (screenshots 03–04) |
| FR-EMP-002 | Must | Done | Auto EMP-NNN code, editable, uniqueness 409 (`backend/app/api/people_routes.py`) |
| FR-EMP-003 | Must | Done | All listed fields incl. optional CNIC/address/bank/emergency; monthly salary basis enforced (drawer screenshot 04) |
| FR-EMP-004 | Must | Done | Active/archived, history preserved |
| FR-EMP-005 | Must | Done | Backend 10-active limit on create/restore/import; archived excluded |
| FR-EMP-006 | Must | Done | Limit error explains + upgrade path (Edition tab); records stay accessible; dashboard/employees show "3 of 10" |
| FR-EMP-007 | Should | Done | Documented CSV export ("Export all CSV") + import with local preview and row-level errors (`EmployeesPage.tsx` `previewImport`) |

### D. Attendance (FR-ATT) — all Done

| FR | Pri | Status | Evidence |
| --- | --- | --- | --- |
| FR-ATT-001 | Must | Done | Present/Absent/Half Day/Leave/Holiday (`AttendancePage.tsx`, screenshot 05) |
| FR-ATT-002 | Must | Done | Bulk mark + correct before save; "Mark all present" |
| FR-ATT-003 | Must | Done | Unique employee+date (upsert) |
| FR-ATT-004 | Must | Done | Correction reason required for saved-status change + audit table/UI (`test_currency_snapshot_divisor_edit_and_correction_reason`) |
| FR-ATT-005 | Must | Done | Daily + monthly summaries by employee |
| FR-ATT-006 | Must | Done | Working days/weekly holidays/manual holidays (Settings Holidays tab; also leave-day counting) |
| FR-ATT-007 | Must | Done | Fully offline, no biometric/external API |

### E. Leave (FR-LEV) — all Done

| FR | Pri | Status | Evidence |
| --- | --- | --- | --- |
| FR-LEV-001 | Must | Done | Categories seeded Annual/Casual/Sick/Unpaid, paid flag, admin CRUD (Settings Leave categories tab) |
| FR-LEV-002 | Must | Done | Entry with dates/type/days/notes; days default = working days excl. holidays (`test_fr_gaps.py::test_leave_default_days_counts_working_days`) |
| FR-LEV-003 | Must | Done | Pending/approved/rejected + Approve/Reject actions visible in list (screenshot 06) |
| FR-LEV-004 | Must | Done | Range validation + overlap rejected 409 |
| FR-LEV-005 | Must | Done | Summary by employee/category (approved); approved unpaid feeds payroll |

### F. Payroll (FR-PAY)

| FR | Pri | Status | Evidence |
| --- | --- | --- | --- |
| FR-PAY-001 | Must | Done | Salary structure basic + earning/deduction components |
| FR-PAY-002 | Must | Done | Monthly only (payroll_period/salary_basis enforced) |
| FR-PAY-003 | Must | Done | Run per month, duplicate month 409, lines reviewed (screenshot 07) |
| FR-PAY-004 | Must | Done | Gross/each deduction/total/net per employee (screenshot 08) |
| FR-PAY-005 | Must | Done | One-time additions/deductions with description (draft only) |
| FR-PAY-006 | Should | Done | Unpaid-absence deduction; divisor visible + editable at creation and via recompute before finalize, UI included (`PayrollPage.tsx`) |
| FR-PAY-007 | Must | Done | Preview warnings: missing salary, pending leave, negative net, no employees; duplicates/invalid amounts blocked |
| FR-PAY-008 | Must | Done | Explicit confirm finalize, read-only after, signed adjustments/reversal recorded |
| FR-PAY-009 | Must | Done | History with inputs/components/unpaid days/divisor/currency/net snapshot |
| FR-PAY-010 | Must | Done | Paid/unpaid + date + reference (admin, Payment column + Actions menu); no bank transfer |
| FR-PAY-011 | Must | Done | Manual/configurable deductions only; no statutory claim (disclaimer on payroll detail, screenshot 08) |

### G. Payslips and reports (FR-OUT) — all Done

| FR | Pri | Status | Evidence |
| --- | --- | --- | --- |
| FR-OUT-001 | Must | Done | PDF payslip, finalized runs only (draft 409 `payroll_not_finalized`; `test_fr_gaps.py::test_payslip_requires_finalized_run_and_includes_logo`) |
| FR-OUT-002 | Must | Done | Company (+contact/logo), employee, code, period, earnings, deductions, net |
| FR-OUT-003 | Must | Done | Employee register, attendance summary, leave summary, payroll register (screenshot 09) |
| FR-OUT-004 | Should | Done | Filters month/employee/status where applicable (Reports filters card) |
| FR-OUT-005 | Must | Done | PDF + CSV export reflecting filters |

### H. Data and backup (FR-DATA)

| FR | Pri | Status | Evidence |
| --- | --- | --- | --- |
| FR-DATA-001 | Must | Done | All data local SQLite + `data/files`, no cloud |
| FR-DATA-002 | Must | Done | Full backup zip: database + all `data/files/**` + `manifest.json` SHA-256 per member (`test_fr_gaps.py::test_backup_includes_files_and_restore_replaces_them`) |
| FR-DATA-003 | Must | Done | Prompted backup: dashboard "Backup due" banner (screenshot 02) + Settings config (interval/enabled/external destination folder, screenshot 12), manual copies to destination, scheduled endpoint + "Run scheduled backup now" (`test_fr_should.py::test_scheduled_backup_config_and_destination`, `test_fr_gaps.py::test_prompted_backup_status`). No OS-level scheduler; the FR allows prompted **or** scheduled |
| FR-DATA-004 | Must | Done | Restore with confirm + verified safety backup first (db+files) |
| FR-DATA-005 | Should | Done | Integrity checksums + encrypted backup (AES-256-GCM, scrypt passphrase, never stored/recoverable, wrong passphrase 422) with passphrase UI for backup and restore (`test_fr_should.py::test_encrypted_backup_roundtrip_and_wrong_passphrase`). Scheduled copies unencrypted by design (passphrase never stored) |
| FR-DATA-006 | Must | Done | CSV/PDF reports, employee CSV, export/all.zip, no subscription gate |
| FR-DATA-007 | Must | Done | Restore validation before touching data: member allowlist, traversal/absolute/backslash/duplicate/symlink rejection, checksum match, size caps, SQLite integrity_check; old db-only backups still restore (`test_fr_gaps.py::test_restore_rejects_traversal_and_checksum_mismatch`, `test_old_backup_without_files_still_restores`) |

### I. Offline, updates, edition (FR-OFF, FR-UPD, FR-ED)

| FR | Pri | Status | Evidence |
| --- | --- | --- | --- |
| FR-OFF-001 | Must | Done | Core workflows offline (local API/SQLite/PDF/backup; screenshots taken against loopback only) |
| FR-OFF-002 | Must | Done | No online sign-in/licence/activation |
| FR-OFF-003 | Must | Done | No telemetry/analytics/cloud/email/SMS/external calls in backend or frontend |
| FR-UPD-001 | Must | **Partial** | Signed manual update implemented end-to-end in app: Ed25519 manifest verify, checksum/traversal checks, verify + apply UI (Settings Updates tab, screenshot 13), stage to `data/updates/<version>`, migrate, `restart_required` (`test_fr_should.py::test_signed_update_verify_and_apply`, `test_update_refused_without_public_key`). **Gaps:** no production signing key provisioned (unset key = updates refused, shown honestly in UI), no release signing process, and **program-file replacement happens via the installer on restart** — the app stages/migrates, it does not swap its own binaries |
| FR-UPD-002 | Must | Done | Verified full backup before migration/update (`app.migrate` + `/update/apply`), abort on backup failure (`test_fr_gaps.py::test_migration_aborts_when_backup_fails`) |
| FR-UPD-003 | Must | Done | Failure preserves data + pre-update backup with recoverable error (`test_fr_gaps.py::test_migration_failure_preserves_backup`, `test_fr_should.py::test_update_migration_failure_preserves_backup_and_data`); no silent delete/reset |
| FR-ED-001 | Must | Done | One-company + 10-active backend enforcement |
| FR-ED-002 | Should | Done | Free HR Payroll identification throughout (shell, auth, footer) + Edition & session upgrade-information tab; data access unblocked |

## Honest remaining gaps (not faked)

1. **Windows installer not built here.** NSIS/MSI config + CI workflow are
   ready; the artefact must be built on Windows/CI and smoke-tested
   (install, shortcut, WebView2 bootstrap, uninstall-keeps-data) before
   FR-INS-001/007 can be called Done. Linux .deb/AppImage are built.
2. **Code signing pending.** No Windows certificate
   (`bundle.windows.certificateThumbprint` unset — unsigned installers
   trigger SmartScreen) and no update-signing key provisioned
   (`HRPAYROLL_UPDATE_PUBLIC_KEY` unset = update packages refused). Both
   need Syftnex-held secrets, deliberately not in the repo.
3. **Update program replacement via installer.** Apply = verify, verified
   backup, stage payload, migrate DB, `restart_required`; replacing
   program files is the installer's job on the next install/restart, not
   an in-app binary swap.
4. **Desktop GUI not launched in this pass** (headless VM): shell lifecycle
   (FR-INS-004/005) is code-inspected, and the same frontend/backend were
   exercised over loopback for the screenshots. A GUI smoke test on Linux
   and Windows remains.
5. Fresh clones still need `frontend/vendor/*.tgz` tarballs or a
   `NODE_AUTH_TOKEN` (`read:packages`) before `npm install` succeeds;
   placeholder app icon (`desktop/src-tauri/icons/source-1024.png`) should
   be replaced with official Syftnex artwork before release.

## Addendum 2026-12-24 — code-review backend fixes

Backend-only pass fixing the high/medium/low backend findings of the
2026-12-24 final code review (frontend/desktop findings are separate
work and unchanged by this addendum). Verification: backend
`ruff format --check` + `ruff check` pass; `pytest -q` — **92 passed**
(was 68; +24 in `backend/tests/test_review_fixes.py`), 1 warning.

Fixed, by area:

- **Payroll day-count**: company setting `unpaid_leave_day_count`
  (`working` default / `calendar`) in settings API + setup, shared
  helper (`app/services/leave_days.py`) used by leave creation and
  the unpaid deduction, fractional days proportional, run-level
  snapshot + recompute override, additive migration/compat.
- **Joining/archiving pro-rata**: employees employed at any point in
  the month enter payroll (mid-month joiners, archived during/after
  the month via new `archived_date`), basic + recurring components
  pro-rated by calendar days employed; absence outside the
  employment window does not deduct.
- **Restore safety**: required tables/columns validated (incl.
  `users`/`companies`, each non-empty), schema-version check
  (`PRAGMA user_version` + manifest `schema_version`, newer refused),
  all session tokens invalidated on restore, exclusive
  reader/writer lock around restore/setup, atomic DB+files swap
  with rollback to the previous data on any post-swap failure.
- **Field-level authz**: reports require the data capability as well
  as `reports.view`; CNIC/bank redacted without
  `employees.salary_view` (employee payloads, export, register);
  notifications fan out only to users holding the relevant
  capability.
- **Zip decompression**: backup/update/encrypted-backup members are
  stream-decompressed with declared + actual size caps; update
  payload is decompressed only after signature verification.
- **Setup/session**: unauthenticated `/setup/status` leaks no
  company name or paths once setup is complete; company singleton
  unique index + exclusive lock guard concurrent setup; backend
  idle auto-lock enforcement (`last_seen_at` vs
  `auto_lock_minutes`) in addition to absolute expiry.
- **Payroll state machine**: finalize blocks on negative net /
  missing salary unless `warnings_acknowledged=true`; one-time
  items and adjustments bounded in count (100/line) and total
  amount; payslip department/designation/bank/joining-date and
  company name/contact/logo snapshotted at finalization.
- **Errors/import**: `IntegrityError` maps to 409 problem details;
  CSV import validates code charset/email/columns/dates, reports
  imported/rejected/partial, per-row savepoints, malformed CSV
  reported not 500.
- **Update/migration**: version comparison refuses downgrades and
  replays of current/staged versions; startup schema mutation
  (`create_all`/compat) takes a verified pre-migration backup first
  when an existing database needs it, aborting without mutating on
  backup failure.
- **PDF**: payslip tables paginate (totals/net on last page);
  non-latin text uses an embedded coverage-selected TrueType font
  with ToUnicode when available, transliteration fallback
  documented (complex-script shaping not performed); logo decode
  capped at 1024×1024 / 1M pixels with fast paths.
- **API standards**: `response_model` output schemas for core
  list/detail routes (`app/api/schemas.py`), bounded
  `limit`/`offset` pagination on collections, `Idempotency-Key`
  support on payroll finalize and payment.

Behaviour changes callers must know: restore invalidates all
sessions (sign in again); finalize with blocking warnings needs
`warnings_acknowledged=true`; unpaid-leave deduction defaults to
working days (was calendar) unless the company setting is changed.
