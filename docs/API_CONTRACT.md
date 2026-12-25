# API contract v1 (backend + frontend build against this)

Base: same-origin `/api` (Vite proxy + backend static serving in prod).
Auth: login/setup return a session token in the body AND set it as an
HttpOnly SameSite=Strict cookie (`hrpayroll_session`, path /api, 7 days;
not Secure — loopback plain HTTP). Dependencies accept Bearer header OR
cookie; a supplied Bearer header is authoritative. Cookie-authenticated
mutations must send `X-HRPayroll-Request: 1` (CSRF defence; 403
`csrf_failed` without it); Bearer mutations need no such header. The
frontend holds the body token in memory only (never web storage) and
restores the session after reload from the cookie via GET /auth/me.
Logout invalidates the session row and expires the cookie.
Errors: RFC 9457 problem details (`application/problem+json`)
`{type, title, status, code, detail, requestId}` plus `errors[]` field
list on 422 validation failures; frontend shows detail. `X-Request-ID`
is echoed only when bounded/valid, else server-generated.
Money: integer minor units (paisa) fields `*_minor`, currency from company.
Dates: ISO `YYYY-MM-DD`, months `YYYY-MM`.

- GET /api/setup/status -> {setup_complete:boolean, company_name:string|null, data_dir, configured_data_dir, restart_required}
- POST /api/setup {admin_name, username, password, company_name, currency, timezone, working_days:number[] (0=Sun..6=Sat), data_dir_confirmed:boolean, data_dir?:absolute path} -> {token, user, company, data_dir, data_dir_applies:current|next_launch, restart_required, existing_database_detected} (different data_dir: validated/created, config file written, DB/files copied unless existing DB there, applies next launch)
- POST /api/auth/login {username,password} -> {token,user,company}
- POST /api/auth/logout -> {ok:true}; GET /api/auth/me -> {user,company}
- GET/PUT /api/company -> company {id,name,address,phone,email,currency,timezone,working_days,unpaid_divisor_days,auto_lock_minutes,payroll_period:'monthly',has_logo,logo_url} (PUT admin-only; payroll_period monthly only in v1)
- Company logo (FR-CMP-001): POST /api/company/logo (admin, multipart PNG/JPEG <=2MB, stored data/files/company-logo.*), GET /api/company/logo (authenticated; fetch via API client, not <img src>), DELETE /api/company/logo (admin). Included in backup + payslip PDF.
- Users (admin-only, FR-AUTH-004): GET/POST /api/users {username,display_name,password,role:admin|operator}, PUT /api/users/{id} {display_name?,role?,password?} (role/password change revokes sessions; last admin cannot be demoted/deleted), DELETE /api/users/{id} (not self/last admin). Operator: employees/attendance/leave/payroll prepare (create/recompute/one-time/payslip)/reports/company+logo GET/backup status; admin-only: company PUT, logo POST/DELETE, holidays+leave-categories write, payroll finalize/adjustments/payment, backup create/restore/config/scheduled, export/all.zip, users, update. Forbidden -> 403 {code:forbidden}.
- GET /api/dashboard -> {active_employees, employee_limit, present_today, on_leave_today, pending_leave, latest_payroll, setup_complete, last_backup_at, backup_due, due_after_days, days_since_backup, scheduled_enabled, destination_configured} (backup prompt signal)
- Employees: GET /api/employees?search=&status=active|archived|all -> {items:[employee], active_count, limit}
  POST /api/employees, GET/PUT /api/employees/{id}, POST /api/employees/{id}/archive, POST /api/employees/{id}/restore
  employee {id,code,name,phone,email,joining_date,department,designation,status,salary_basis,cnic,address,bank_details,emergency_contact}
  GET /api/employees/export.csv ; POST /api/employees/import (multipart csv) -> {imported,errors:[{row,error}]}
- Salary: GET/PUT /api/employees/{id}/salary-structure {basic_minor, components:[{name,kind:earning|deduction,amount_minor}]}
- Attendance: GET /api/attendance?date= -> {date, items:[{employee_id,employee_name,code,status|null,note}]}
  POST /api/attendance/bulk {date, entries:[{employee_id,status,note,reason}]} (upsert; changing a saved status requires reason -> 422 correction_reason_required; audit retained)
  GET /api/attendance/monthly?month= -> {month, items:[{employee_id,employee_name,present,absent,half_day,leave,holiday}]}
  GET /api/attendance/audit?employee_id= -> {items:[{id,employee_id,date,old_status,new_status,reason,actor,created_at}]}
- Holidays: GET/POST /api/holidays, DELETE /api/holidays/{id} {id,date,name}
- Leave categories: GET/POST /api/leave-categories, PUT/DELETE /api/leave-categories/{id} {id,name,is_paid}
- Leave: GET /api/leave?status= -> {items:[{id,employee_id,employee_name,category_id,category_name,start_date,end_date,days,status,notes}]}
  POST /api/leave (days optional: defaults to company working days excl. holidays), POST /api/leave/{id}/approve, POST /api/leave/{id}/reject
  GET /api/leave/summary -> {items:[{employee_id,employee_name,category_name,days}]}
- Payroll: GET /api/payroll -> {items:[run summary]}; POST /api/payroll {month, unpaid_divisor_days?} -> run detail (draft, computed preview + warnings[])
  GET /api/payroll/{id} -> {id,month,status:draft|finalized,unpaid_divisor_days,warnings,lines:[{id,employee_id,employee_name,code,basic_minor,gross_minor,deductions_minor,net_minor,unpaid_days,components:[{name,kind,amount_minor}],paid_status,paid_date,payment_reference}], totals:{gross_minor,deductions_minor,net_minor}, adjustments:[{id,line_id,description,amount_minor,created_at}]}
  POST /api/payroll/{id}/recompute {unpaid_divisor_days?} (divisor editable pre-finalize); run includes currency snapshot; POST /api/payroll/{id}/lines/{line_id}/one-time {description,kind,amount_minor}
  POST /api/payroll/{id}/finalize {confirm:true}; POST /api/payroll/{id}/adjustments {line_id,description,amount_minor}
  POST /api/payroll/{id}/lines/{line_id}/payment {paid_status:paid|unpaid,paid_date,payment_reference}
  GET /api/payroll/{id}/lines/{line_id}/payslip.pdf (finalized runs only -> draft 409 payroll_not_finalized; includes company logo/contact if set)
- Reports: GET /api/reports/{employee-register|attendance-summary|leave-summary|payroll-register}.csv?month=&employee_id=&status=
  same with .pdf
- Backup: GET /api/backup/status -> {last_backup_at,backup_due,due_after_days,days_since_backup,scheduled_enabled,destination_configured}; GET/PUT /api/backup/config (admin) {interval_days,destination_dir:absolute|null,enabled}; POST /api/backup (admin, optional JSON {passphrase>=8}) -> download zip (db+data/files+manifest sha256) or .zip.enc (AES-256-GCM/scrypt) when passphrase; copies to configured destination (X-Backup-Saved-To header); POST /api/backup/scheduled (admin) {force?} -> writes to destination when due or {skipped:true}; POST /api/backup/restore (admin, multipart zip, confirm field, passphrase field if encrypted) -> {ok, safety_backup} (traversal/checksum/wrong-passphrase rejected 422)
- Update (admin, FR-UPD-001): GET /api/update/status -> {current_version,public_key_configured,staged_version,staged_at}; POST /api/update/verify (multipart package zip: manifest.json+manifest.sig Ed25519+payload sha256) -> {ok,version,release_notes,files}; POST /api/update/apply (multipart, confirm) -> {ok,version,staged_to,safety_backup,restart_required,note} (verified pre-update backup, stage data/updates/<version>, migrate; failure 500 preserves data+backup; no HRPAYROLL_UPDATE_PUBLIC_KEY configured -> 422 refused)
  GET /api/export/all.zip (csv exports bundle)
- Roles & permissions: GET /api/roles/permissions -> {roles:[{id:admin|operator,label}], groups:[{id,label,capabilities:[{id,label,sensitive,cells:{admin:{enabled,source:explicit|locked,editable,reason?},operator:{...}}}]}], can_edit} (needs roles.view, both roles by default; cells are read-only unless the caller holds roles.manage). PUT /api/roles/permissions {changes:[{role_id,capability_id,enabled}]} (roles.manage, locked core admin-only) -> matrix + {applied}; overrides stored in role_permissions (returning to a catalog default deletes the override) and enforced by every route's permission check immediately, default-deny for unknown role/capability. Locked: admin core (users.manage, roles.manage, backup.restore, update.manage, audit.view_all) locked on; operator users.manage/roles.manage/backup.restore/update.manage locked off (cannot be granted) -> 422 permission_locked; unknown -> 422 unknown_permission; duplicates -> 422. Login/setup/me user objects include permissions:[capability ids] (effective). Capability catalog + defaults: backend/app/services/permissions.py (operator defaults preserve the historical split; e.g. payroll.finalize/company.settings/backup.create/export.all/audit.view_all are grantable, sensitive).
- Audit log: GET /api/audit-log?search=&action=&entity_type=&actor=&date_from=&date_to=&limit=200&offset=0 -> {items:[{id,actor_id,actor,actor_role,action,entity_type,entity_id,summary,created_at (UTC, Z)}], total, scope:all|own, limit, offset, filters:{actions,entity_types,actors}} newest first. audit.view_all (admin, locked) sees all; audit.view_own (operator default) sees only own entries and filters cannot widen scope; neither -> 403 forbidden. Logged (actor/action/entity/summary/UTC, never secrets): auth.setup/login/login_failed/logout, employee create/update/archive/restore/import/export/salary_update, attendance.correction, leave create/approve/reject, payroll create/recompute/one_time_item/finalize/adjustment/payment/payslip_download, report.export, data.export_all, backup create/scheduled_create/restore (restore entry written into the restored DB), settings company_update/company_logo_*/holiday_*/leave_category_*/backup_config, user create/update/role_change/delete, roles.permission_update, update verify/apply, notification read/read_all.
- Notifications: GET /api/notifications?limit=50&unread_only=false -> {items:[{id,kind,title,body,view,entity_type,entity_id,read,read_at,created_at}], unread_count}; POST /api/notifications/{id}/read; POST /api/notifications/read-all. Per-user rows/read state (fan-out at creation, actor included). Events: leave_pending/approved/rejected, payroll_draft_ready/finalized/paid (all lines paid), backup_due (raised lazily on list, deduped per last-backup+interval, resolved when a backup is taken), backup_scheduled, employee_limit_reached (on crossing to the limit), attendance_correction. `view` is the frontend page a click navigates to.
- GET /health unchanged.

Frontend screens: Setup wizard (FormPage steps), Login, Dashboard, Employees (+detail/salary), Attendance, Leave, Payroll (list + full-page WorkflowStepper process: Review attendance -> Inputs -> Preview -> Finalize -> Payslips -> Paid), Reports, Roles & permissions (PermissionMatrix, admin edits/operator view), Audit log (DataTable listing, filters/search, own-scope for operators), Settings (company/holidays/categories/backup/restore/appearance sidebar layout/edition info), header NotificationMenu (real data, click navigates). Sidebar layout picker lives in the OrganizationSwitcher dialog footer and Settings > Appearance (host localStorage, same value as shell variant).
