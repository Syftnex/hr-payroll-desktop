// API client for the local backend. Contract: docs/API_CONTRACT.md.
// Base is same-origin /api (Vite proxy in dev, backend static serving in prod).
//
// Auth (HttpOnly cookie session): login/setup set the session token
// as an HttpOnly SameSite=Strict cookie (path /api) and also return
// it in the JSON body. The body token is held in memory only — never
// in sessionStorage/localStorage, so XSS cannot read a persisted
// credential — and sent as a Bearer header while the page lives.
// On reload the memory copy is gone and the session is restored
// from the cookie via GET /auth/me (requests send
// `credentials: 'same-origin'`). Every request also carries the
// X-HRPayroll-Request custom header: the backend requires it for
// cookie-authenticated mutations (CSRF defence on top of
// SameSite=Strict, since a cross-site request cannot add custom
// headers without a CORS preflight this API never approves).

// Legacy key from before cookie auth; purged so a token stored by an
// older build does not linger in sessionStorage.
const LEGACY_TOKEN_KEY = 'syftnex-hr-payroll-token'
try {
  sessionStorage.removeItem(LEGACY_TOKEN_KEY)
} catch {
  // Storage unavailable: nothing to purge.
}

let memoryToken: string | null = null

export function getToken(): string | null {
  return memoryToken
}

export function setToken(token: string | null): void {
  memoryToken = token
  try {
    sessionStorage.removeItem(LEGACY_TOKEN_KEY)
    if (!token) sessionStorage.removeItem(USER_KEY)
  } catch {
    // Storage unavailable: the in-memory copy is already updated.
  }
}

const USER_KEY = 'syftnex-hr-payroll-user-id'

export function setCurrentUserId(id: number | null): void {
  if (id === null) sessionStorage.removeItem(USER_KEY)
  else sessionStorage.setItem(USER_KEY, String(id))
}

/** Per-user saved-view key (docs/api.md: distinct keys per user on
 * shared devices, so one user's saved searches never leak to another). */
export function savedViewsKeyFor(table: string): string {
  const user = sessionStorage.getItem(USER_KEY) ?? 'anon'
  return `syftnex-hr-payroll:${table}:u${user}:v1`
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string | undefined

  constructor(status: number, detail: string, code?: string) {
    super(detail)
    this.status = status
    this.code = code
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

async function throwFromResponse(response: Response): Promise<never> {
  let detail = `Request failed (${response.status})`
  let code: string | undefined
  try {
    const body: unknown = await response.json()
    if (isRecord(body)) {
      if (typeof body.detail === 'string' && body.detail) detail = body.detail
      else if (typeof body.title === 'string' && body.title) detail = body.title
      if (typeof body.code === 'string') code = body.code
    }
  } catch {
    // Non-JSON error body: keep the status-based message.
  }
  if (response.status === 401) setToken(null)
  throw new ApiError(response.status, detail, code)
}

function authHeaders(): Record<string, string> {
  const headers: Record<string, string> = { 'X-HRPayroll-Request': '1' }
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  return headers
}

export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'DELETE'

export async function api<T>(
  path: string,
  init?: { method?: HttpMethod; body?: unknown },
): Promise<T> {
  const headers: Record<string, string> = { ...authHeaders() }
  let body: string | undefined
  if (init?.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(init.body)
  }
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method: init?.method ?? 'GET',
      credentials: 'same-origin',
      headers,
      ...(body !== undefined ? { body } : {}),
    })
  } catch {
    throw new ApiError(
      0,
      'Cannot reach the local Syftnex HR & Payroll service. Make sure the application is running, then try again.',
    )
  }
  if (!response.ok) return throwFromResponse(response)
  const data: unknown = await response.json().catch(() => null)
  return parseApiResponse<T>(path, init?.method ?? 'GET', data, response.status)
}

export async function apiUpload<T>(path: string, form: FormData): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method: 'POST',
      credentials: 'same-origin',
      headers: authHeaders(),
      body: form,
    })
  } catch {
    throw new ApiError(
      0,
      'Cannot reach the local Syftnex HR & Payroll service. Make sure the application is running, then try again.',
    )
  }
  if (!response.ok) return throwFromResponse(response)
  const data: unknown = await response.json().catch(() => null)
  return parseApiResponse<T>(path, 'POST', data, response.status)
}

export interface DownloadResult {
  /** Filename actually used (server Content-Disposition wins when sent). */
  filename: string
  /** X-Backup-Saved-To header: copy also written to the backup destination. */
  savedTo: string | null
}

/** Download a file response (CSV/PDF/ZIP) as an attachment. */
export async function apiDownload(
  path: string,
  filename: string,
  method: 'GET' | 'POST' = 'GET',
  body?: unknown,
): Promise<DownloadResult> {
  const headers: Record<string, string> = { ...authHeaders() }
  let payload: string | undefined
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method,
      credentials: 'same-origin',
      headers,
      ...(payload !== undefined ? { body: payload } : {}),
    })
  } catch {
    throw new ApiError(
      0,
      'Cannot reach the local Syftnex HR & Payroll service. Make sure the application is running, then try again.',
    )
  }
  if (!response.ok) return throwFromResponse(response)
  const disposition = response.headers.get('Content-Disposition') ?? ''
  const serverName = /filename="?([^";]+)"?/.exec(disposition)?.[1]
  const usedName = serverName ?? filename
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = usedName
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
  return {
    filename: usedName,
    savedTo: response.headers.get('X-Backup-Saved-To'),
  }
}

/**
 * Fetch a binary response authenticated (e.g. the company logo,
 * which must not be loaded via a plain <img src>). Caller owns the Blob
 * and must revoke any object URL created from it.
 */
export async function apiBlob(path: string): Promise<Blob> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      credentials: 'same-origin',
      headers: authHeaders(),
    })
  } catch {
    throw new ApiError(
      0,
      'Cannot reach the local Syftnex HR & Payroll service. Make sure the application is running, then try again.',
    )
  }
  if (!response.ok) return throwFromResponse(response)
  return response.blob()
}

export function errorMessage(error: unknown): string {
  if (error instanceof Error && error.message) return error.message
  return 'Something went wrong. Please try again.'
}

// ---- Contract types -------------------------------------------------------

export type UserRole = 'admin' | 'operator'

export interface User {
  id: number
  username: string
  display_name: string
  role: UserRole
  /** Effective capability ids from the backend (roles & permissions). */
  permissions?: string[]
}

export function isAdmin(user: User | null | undefined): boolean {
  return user?.role === 'admin'
}

/**
 * Whether the signed-in user's role holds a capability. The backend
 * enforces every call; this only shows/hides actions. Sessions from
 * before permissions were returned fall back to the role defaults
 * for the two navigation capabilities, and to admin-only otherwise.
 */
export function hasPermission(
  user: User | null | undefined,
  capability: string,
): boolean {
  if (!user) return false
  if (user.permissions) return user.permissions.includes(capability)
  if (capability === 'roles.view' || capability === 'audit.view_own')
    return true
  return user.role === 'admin'
}

export interface PermissionCellData {
  enabled: boolean
  source: 'explicit' | 'inherited' | 'locked'
  editable: boolean
  reason?: string
}

export interface PermissionMatrixData {
  roles: { id: string; label: string }[]
  groups: {
    id: string
    label: string
    capabilities: {
      id: string
      label: string
      sensitive: boolean
      cells: Record<string, PermissionCellData>
    }[]
  }[]
  can_edit: boolean
  applied?: number
}

export interface AuditLogEntry {
  id: number
  actor_id: number | null
  actor: string
  actor_role: string | null
  action: string
  entity_type: string
  entity_id: string | null
  summary: string
  created_at: string
}

export interface AuditLogList {
  items: AuditLogEntry[]
  total: number
  scope: 'all' | 'own'
  limit: number
  offset: number
  filters: {
    actions: string[]
    entity_types: string[]
    actors: string[]
  }
}

export type UnpaidLeaveBasis = 'calendar' | 'working'

export interface Company {
  id: number
  name: string
  address: string | null
  phone: string | null
  email: string | null
  currency: string
  timezone: string
  working_days: number[]
  unpaid_divisor_days: number
  /** How unpaid-leave days are counted for payroll deduction.
   * Optional: older backends omit it; treat missing as 'working'. */
  unpaid_leave_day_count?: UnpaidLeaveBasis
  auto_lock_minutes: number
  payroll_period?: string
  has_logo?: boolean
  /** Authenticated endpoint; fetch via the API client, not <img src>. */
  logo_url?: string | null
}

export interface SessionResponse {
  token: string
  user: User
  company: Company
  /** Setup only: chosen/current data directory details. */
  data_dir?: string
  data_dir_applies?: 'current' | 'next_launch'
  restart_required?: boolean
  existing_database_detected?: boolean
  data_copied_to_chosen_dir?: boolean
}

export interface SetupStatus {
  setup_complete: boolean
  company_name: string | null
  data_dir?: string
  configured_data_dir?: string | null
  restart_required?: boolean
}

export interface DashboardData {
  active_employees: number
  employee_limit: number
  present_today: number
  on_leave_today: number
  pending_leave: number
  latest_payroll: {
    month: string
    status: string
    currency?: string
    /** Null when payroll.view is revoked for this role. */
    net_minor: number | null
  } | null
  setup_complete: boolean
  last_backup_at?: string | null
  backup_due?: boolean
  due_after_days?: number
  days_since_backup?: number | null
  scheduled_enabled?: boolean
  destination_configured?: boolean
}

export interface BackupStatus {
  last_backup_at: string | null
  backup_due: boolean
  due_after_days: number
  days_since_backup: number | null
  scheduled_enabled: boolean
  destination_configured: boolean
}

export interface BackupConfig {
  interval_days: number
  destination_dir: string | null
  enabled: boolean
}

export interface ScheduledBackupResult extends Partial<BackupStatus> {
  ok: boolean
  skipped: boolean
  reason?: string
  saved_to?: string
}

export interface UpdateStatus {
  current_version: string
  public_key_configured: boolean
  staged_version: string | null
  staged_at: string | null
}

export interface UpdateVerifyResult {
  ok: boolean
  version: string
  release_notes: string | null
  files: string[]
}

export interface UpdateApplyResult {
  ok: boolean
  version: string
  staged_to: string
  safety_backup: string
  restart_required: boolean
  note: string
}

export type EmployeeStatus = 'active' | 'archived'

export interface Employee {
  id: number
  code: string
  name: string
  phone: string | null
  email: string | null
  joining_date: string | null
  department: string | null
  designation: string | null
  status: EmployeeStatus
  salary_basis: string
  cnic: string | null
  address: string | null
  bank_details: string | null
  emergency_contact: string | null
}

export interface EmployeeList {
  items: Employee[]
  active_count: number
  limit: number
}

export interface SalaryComponent {
  name: string
  kind: 'earning' | 'deduction'
  amount_minor: number
}

export interface SalaryStructure {
  basic_minor: number
  components: SalaryComponent[]
}

export type AttendanceStatus =
  'present' | 'absent' | 'half_day' | 'leave' | 'holiday'

export interface AttendanceDayItem {
  employee_id: number
  employee_name: string
  code: string
  status: AttendanceStatus | null
  note: string | null
}

export interface AttendanceMonthlyItem {
  employee_id: number
  employee_name: string
  present: number
  absent: number
  half_day: number
  leave: number
  holiday: number
}

export interface AttendanceAuditItem {
  id: number
  employee_id: number
  date: string
  old_status: string | null
  new_status: string | null
  reason: string | null
  actor: string
  created_at: string
}

export interface Holiday {
  id: number
  date: string
  name: string
}

export interface LeaveCategory {
  id: number
  name: string
  is_paid: boolean
}

export type LeaveStatus = 'pending' | 'approved' | 'rejected'

export interface LeaveRequest {
  id: number
  employee_id: number
  employee_name: string
  category_id: number
  category_name: string
  start_date: string
  end_date: string
  days: number
  status: LeaveStatus
  notes: string | null
}

export interface LeaveSummaryItem {
  employee_id: number
  employee_name: string
  category_name: string
  days: number
}

export interface PayrollLine {
  id: number
  employee_id: number
  employee_name: string
  code: string
  basic_minor: number
  gross_minor: number
  deductions_minor: number
  net_minor: number
  unpaid_days: number
  components: SalaryComponent[]
  paid_status: 'paid' | 'unpaid'
  paid_date: string | null
  payment_reference: string | null
}

export interface PayrollAdjustment {
  id: number
  line_id: number
  description: string
  amount_minor: number
  created_at: string
}

export type PayrollWarning =
  string | { message?: string; detail?: string; employee_name?: string }

export interface PayrollRun {
  id: number
  month: string
  status: 'draft' | 'finalized'
  unpaid_divisor_days: number
  currency?: string
  warnings: PayrollWarning[]
  lines: PayrollLine[]
  totals: { gross_minor: number; deductions_minor: number; net_minor: number }
  adjustments: PayrollAdjustment[]
}

export interface PayrollRunSummary {
  id: number
  month: string
  status: 'draft' | 'finalized'
  currency?: string
  net_minor?: number
  totals?: { gross_minor: number; deductions_minor: number; net_minor: number }
}

export type NotificationKind =
  | 'leave_pending'
  | 'leave_approved'
  | 'leave_rejected'
  | 'payroll_draft_ready'
  | 'payroll_finalized'
  | 'payroll_paid'
  | 'backup_due'
  | 'backup_scheduled'
  | 'employee_limit_reached'
  | 'attendance_correction'

export interface AppNotification {
  id: number
  kind: NotificationKind | string
  title: string
  body: string | null
  /** Frontend page a click navigates to (dashboard/employees/...). */
  view: string
  entity_type: string | null
  entity_id: number | null
  read: boolean
  read_at: string | null
  created_at: string
}

export interface NotificationList {
  items: AppNotification[]
  unread_count: number
}

export interface ImportResult {
  imported: number
  errors: { row: number; error: string }[]
}

// ---- Runtime response validation ------------------------------------------
//
// The interfaces above are compile-time only; a malformed or changed
// backend response must fail here with a clear ApiError instead of
// crashing a page later on an undefined field. Every endpoint the app
// calls has a shape check below (method + path pattern). Checks are
// tolerant of extra fields and of null where an optional field is
// absent, but required fields must be present with the right type.
// Action endpoints whose result the UI ignores only require a JSON
// object. An endpoint with no registered check also only requires a
// JSON object — register a check here when adding a new call whose
// fields the UI reads.

type Check = (value: unknown) => boolean

const isString: Check = (value) => typeof value === 'string'
const isNumber: Check = (value) =>
  typeof value === 'number' && Number.isFinite(value)
const isBoolean: Check = (value) => typeof value === 'boolean'
const oneOf =
  (...values: string[]): Check =>
  (value) =>
    typeof value === 'string' && values.includes(value)
/** Optional field: may be absent or null, otherwise must match. */
const opt =
  (check: Check): Check =>
  (value) =>
    value === undefined || value === null || check(value)
/** Nullable required field. */
const nullable =
  (check: Check): Check =>
  (value) =>
    value === null || check(value)
const arrayOf =
  (check: Check): Check =>
  (value) =>
    Array.isArray(value) && value.every(check)
const shape =
  (fields: Record<string, Check>): Check =>
  (value) =>
    isRecord(value) &&
    Object.entries(fields).every(([key, check]) => check(value[key]))
const itemsOf = (check: Check): Check => shape({ items: arrayOf(check) })
const anyRecord: Check = (value) => isRecord(value)

const userCheck = shape({
  id: isNumber,
  username: isString,
  display_name: isString,
  role: oneOf('admin', 'operator'),
  permissions: opt(arrayOf(isString)),
})

const companyCheck = shape({
  id: isNumber,
  name: isString,
  address: nullable(isString),
  phone: nullable(isString),
  email: nullable(isString),
  currency: isString,
  timezone: isString,
  working_days: arrayOf(isNumber),
  unpaid_divisor_days: isNumber,
  unpaid_leave_day_count: opt(oneOf('calendar', 'working')),
  auto_lock_minutes: isNumber,
  payroll_period: opt(isString),
  has_logo: opt(isBoolean),
  logo_url: opt(isString),
})

const sessionCheck = shape({
  token: isString,
  user: userCheck,
  company: companyCheck,
  data_dir: opt(isString),
  data_dir_applies: opt(oneOf('current', 'next_launch')),
  restart_required: opt(isBoolean),
  existing_database_detected: opt(isBoolean),
  data_copied_to_chosen_dir: opt(isBoolean),
})

const employeeCheck = shape({
  id: isNumber,
  code: isString,
  name: isString,
  phone: nullable(isString),
  email: nullable(isString),
  joining_date: nullable(isString),
  department: nullable(isString),
  designation: nullable(isString),
  status: oneOf('active', 'archived'),
  salary_basis: isString,
  cnic: nullable(isString),
  address: nullable(isString),
  bank_details: nullable(isString),
  emergency_contact: nullable(isString),
})

const salaryComponentCheck = shape({
  name: isString,
  kind: oneOf('earning', 'deduction'),
  amount_minor: isNumber,
})

const payrollLineCheck = shape({
  id: isNumber,
  employee_id: isNumber,
  employee_name: isString,
  code: isString,
  basic_minor: isNumber,
  gross_minor: isNumber,
  deductions_minor: isNumber,
  net_minor: isNumber,
  unpaid_days: isNumber,
  components: arrayOf(salaryComponentCheck),
  paid_status: oneOf('paid', 'unpaid'),
  paid_date: nullable(isString),
  payment_reference: nullable(isString),
})

const payrollRunCheck = shape({
  id: isNumber,
  month: isString,
  status: oneOf('draft', 'finalized'),
  unpaid_divisor_days: isNumber,
  currency: opt(isString),
  warnings: arrayOf((value) => isString(value) || isRecord(value)),
  lines: arrayOf(payrollLineCheck),
  totals: shape({
    gross_minor: isNumber,
    deductions_minor: isNumber,
    net_minor: isNumber,
  }),
  adjustments: arrayOf(
    shape({
      id: isNumber,
      line_id: isNumber,
      description: isString,
      amount_minor: isNumber,
      created_at: isString,
    }),
  ),
})

const dashboardCheck = shape({
  active_employees: isNumber,
  employee_limit: isNumber,
  present_today: isNumber,
  on_leave_today: isNumber,
  pending_leave: isNumber,
  latest_payroll: nullable(
    shape({
      month: isString,
      status: isString,
      currency: opt(isString),
      net_minor: nullable(isNumber),
    }),
  ),
  setup_complete: isBoolean,
  last_backup_at: opt(isString),
  backup_due: opt(isBoolean),
  due_after_days: opt(isNumber),
  days_since_backup: opt(isNumber),
  scheduled_enabled: opt(isBoolean),
  destination_configured: opt(isBoolean),
})

const backupStatusCheck = shape({
  last_backup_at: nullable(isString),
  backup_due: isBoolean,
  due_after_days: isNumber,
  days_since_backup: nullable(isNumber),
  scheduled_enabled: isBoolean,
  destination_configured: isBoolean,
})

const RESPONSE_CHECKS: { method: string; pattern: RegExp; check: Check }[] = [
  {
    method: 'GET',
    pattern: /^\/setup\/status$/,
    check: shape({
      setup_complete: isBoolean,
      company_name: nullable(isString),
      data_dir: opt(isString),
      configured_data_dir: opt(isString),
      restart_required: opt(isBoolean),
    }),
  },
  { method: 'POST', pattern: /^\/setup$/, check: sessionCheck },
  { method: 'POST', pattern: /^\/auth\/login$/, check: sessionCheck },
  {
    method: 'GET',
    pattern: /^\/auth\/me$/,
    check: shape({ user: userCheck, company: companyCheck }),
  },
  { method: 'GET', pattern: /^\/dashboard$/, check: dashboardCheck },
  { method: 'GET', pattern: /^\/company$/, check: companyCheck },
  { method: 'PUT', pattern: /^\/company$/, check: companyCheck },
  { method: 'POST', pattern: /^\/company\/logo$/, check: companyCheck },
  { method: 'DELETE', pattern: /^\/company\/logo$/, check: companyCheck },
  {
    method: 'GET',
    pattern: /^\/employees$/,
    check: shape({
      items: arrayOf(employeeCheck),
      active_count: isNumber,
      limit: isNumber,
    }),
  },
  { method: 'POST', pattern: /^\/employees$/, check: employeeCheck },
  {
    method: 'POST',
    pattern: /^\/employees\/import$/,
    check: shape({
      imported: isNumber,
      errors: arrayOf(shape({ row: isNumber, error: isString })),
    }),
  },
  { method: 'GET', pattern: /^\/employees\/\d+$/, check: employeeCheck },
  { method: 'PUT', pattern: /^\/employees\/\d+$/, check: employeeCheck },
  {
    method: 'GET',
    pattern: /^\/employees\/\d+\/salary-structure$/,
    check: shape({
      basic_minor: isNumber,
      components: arrayOf(salaryComponentCheck),
    }),
  },
  {
    method: 'PUT',
    pattern: /^\/employees\/\d+\/salary-structure$/,
    check: shape({
      basic_minor: isNumber,
      components: arrayOf(salaryComponentCheck),
    }),
  },
  {
    method: 'GET',
    pattern: /^\/attendance$/,
    check: shape({
      date: isString,
      items: arrayOf(
        shape({
          employee_id: isNumber,
          employee_name: isString,
          code: isString,
          status: nullable(
            oneOf('present', 'absent', 'half_day', 'leave', 'holiday'),
          ),
          note: nullable(isString),
        }),
      ),
    }),
  },
  {
    method: 'GET',
    pattern: /^\/attendance\/monthly$/,
    check: shape({
      month: isString,
      items: arrayOf(
        shape({
          employee_id: isNumber,
          employee_name: isString,
          present: isNumber,
          absent: isNumber,
          half_day: isNumber,
          leave: isNumber,
          holiday: isNumber,
        }),
      ),
    }),
  },
  {
    method: 'GET',
    pattern: /^\/attendance\/audit$/,
    check: itemsOf(
      shape({
        id: isNumber,
        employee_id: isNumber,
        date: isString,
        old_status: nullable(isString),
        new_status: nullable(isString),
        reason: nullable(isString),
        actor: isString,
        created_at: isString,
      }),
    ),
  },
  {
    method: 'GET',
    pattern: /^\/leave$/,
    check: itemsOf(
      shape({
        id: isNumber,
        employee_id: isNumber,
        employee_name: isString,
        category_id: isNumber,
        category_name: isString,
        start_date: isString,
        end_date: isString,
        days: isNumber,
        status: oneOf('pending', 'approved', 'rejected'),
        notes: nullable(isString),
      }),
    ),
  },
  {
    method: 'GET',
    pattern: /^\/leave\/summary$/,
    check: itemsOf(
      shape({
        employee_id: isNumber,
        employee_name: isString,
        category_name: isString,
        days: isNumber,
      }),
    ),
  },
  {
    method: 'GET',
    pattern: /^\/leave-categories$/,
    check: itemsOf(
      shape({
        id: isNumber,
        name: isString,
        is_paid: isBoolean,
      }),
    ),
  },
  {
    method: 'GET',
    pattern: /^\/holidays$/,
    check: itemsOf(
      shape({
        id: isNumber,
        date: isString,
        name: isString,
      }),
    ),
  },
  {
    method: 'GET',
    pattern: /^\/payroll$/,
    check: itemsOf(
      shape({
        id: isNumber,
        month: isString,
        status: oneOf('draft', 'finalized'),
        currency: opt(isString),
        net_minor: opt(isNumber),
        totals: opt(
          shape({
            gross_minor: isNumber,
            deductions_minor: isNumber,
            net_minor: isNumber,
          }),
        ),
      }),
    ),
  },
  { method: 'POST', pattern: /^\/payroll$/, check: payrollRunCheck },
  { method: 'GET', pattern: /^\/payroll\/\d+$/, check: payrollRunCheck },
  {
    method: 'GET',
    pattern: /^\/notifications$/,
    check: shape({
      items: arrayOf(
        shape({
          id: isNumber,
          kind: isString,
          title: isString,
          body: nullable(isString),
          view: isString,
          entity_type: nullable(isString),
          entity_id: nullable(isNumber),
          read: isBoolean,
          read_at: nullable(isString),
          created_at: isString,
        }),
      ),
      unread_count: isNumber,
    }),
  },
  {
    method: 'POST',
    pattern: /^\/notifications\/\d+\/read$/,
    check: shape({
      unread_count: isNumber,
    }),
  },
  { method: 'GET', pattern: /^\/users$/, check: itemsOf(userCheck) },
  { method: 'GET', pattern: /^\/backup\/status$/, check: backupStatusCheck },
  {
    method: 'GET',
    pattern: /^\/backup\/config$/,
    check: shape({
      interval_days: isNumber,
      destination_dir: nullable(isString),
      enabled: isBoolean,
    }),
  },
  {
    method: 'PUT',
    pattern: /^\/backup\/config$/,
    check: shape({
      interval_days: isNumber,
      destination_dir: nullable(isString),
      enabled: isBoolean,
    }),
  },
  {
    method: 'POST',
    pattern: /^\/backup\/scheduled$/,
    check: shape({
      ok: isBoolean,
      skipped: isBoolean,
      reason: opt(isString),
      saved_to: opt(isString),
    }),
  },
  {
    method: 'POST',
    pattern: /^\/backup\/restore$/,
    check: shape({
      ok: isBoolean,
      safety_backup: opt(isString),
    }),
  },
  {
    method: 'GET',
    pattern: /^\/update\/status$/,
    check: shape({
      current_version: isString,
      public_key_configured: isBoolean,
      staged_version: nullable(isString),
      staged_at: nullable(isString),
    }),
  },
  {
    method: 'POST',
    pattern: /^\/update\/verify$/,
    check: shape({
      ok: isBoolean,
      version: isString,
      release_notes: nullable(isString),
      files: arrayOf(isString),
    }),
  },
  {
    method: 'POST',
    pattern: /^\/update\/apply$/,
    check: shape({
      ok: isBoolean,
      version: isString,
      staged_to: isString,
      safety_backup: isString,
      restart_required: isBoolean,
      note: isString,
    }),
  },
  {
    method: 'GET',
    pattern: /^\/roles\/permissions$/,
    check: shape({
      roles: arrayOf(shape({ id: isString, label: isString })),
      groups: arrayOf(
        shape({
          id: isString,
          label: isString,
          capabilities: arrayOf(
            shape({
              id: isString,
              label: isString,
              sensitive: isBoolean,
              cells: (value) =>
                isRecord(value) &&
                Object.values(value).every(
                  shape({
                    enabled: isBoolean,
                    source: oneOf('explicit', 'inherited', 'locked'),
                    editable: isBoolean,
                    reason: opt(isString),
                  }),
                ),
            }),
          ),
        }),
      ),
      can_edit: isBoolean,
      applied: opt(isNumber),
    }),
  },
  {
    method: 'PUT',
    pattern: /^\/roles\/permissions$/,
    check: shape({
      roles: arrayOf(shape({ id: isString, label: isString })),
      groups: arrayOf(anyRecord),
      can_edit: isBoolean,
      applied: opt(isNumber),
    }),
  },
  {
    method: 'GET',
    pattern: /^\/audit-log$/,
    check: shape({
      items: arrayOf(
        shape({
          id: isNumber,
          actor_id: nullable(isNumber),
          actor: isString,
          actor_role: nullable(isString),
          action: isString,
          entity_type: isString,
          entity_id: nullable(isString),
          summary: isString,
          created_at: isString,
        }),
      ),
      total: isNumber,
      scope: oneOf('all', 'own'),
      limit: isNumber,
      offset: isNumber,
      filters: shape({
        actions: arrayOf(isString),
        entity_types: arrayOf(isString),
        actors: arrayOf(isString),
      }),
    }),
  },
]

/**
 * Validate a JSON response body against the registered shape for the
 * endpoint. Exported for tests. Throws ApiError on a shape mismatch so
 * callers surface the same "unexpected response" message as before.
 */
export function parseApiResponse<T>(
  path: string,
  method: string,
  data: unknown,
  status = 200,
): T {
  const pathname = path.split('?')[0] ?? path
  const entry = RESPONSE_CHECKS.find(
    (candidate) =>
      candidate.method === method && candidate.pattern.test(pathname),
  )
  const check = entry?.check ?? anyRecord
  if (!check(data)) {
    throw new ApiError(
      status,
      'The local service returned an unexpected response. Please try again.',
    )
  }
  // Safe: `check` just verified the shape the caller typed as T
  // (or, for unregistered/action endpoints, that it is a JSON object
  // whose fields the caller does not read).
  return data as T
}

// ---- Formatting -----------------------------------------------------------

/** Money is integer minor units (paisa). Render in the company currency.
 * Formatting/parsing below use integer/string arithmetic only — minor
 * units never pass through binary floating point. */
export function formatMoney(minor: number, currency = 'PKR'): string {
  const sign = minor < 0 ? '-' : ''
  const absolute = Math.abs(Math.trunc(minor))
  const major = Math.floor(absolute / 100)
  const cents = String(absolute % 100).padStart(2, '0')
  const grouped = major.toLocaleString('en-PK')
  try {
    const parts = new Intl.NumberFormat('en-PK', {
      style: 'currency',
      currency,
    }).formatToParts(0)
    const symbol = parts.find((part) => part.type === 'currency')?.value
    if (symbol) return `${sign}${symbol} ${grouped}.${cents}`
  } catch {
    // Unknown currency code: fall through to the code-prefixed form.
  }
  return `${sign}${currency} ${grouped}.${cents}`
}

/** Parse a major-unit amount typed by the user ("150000", "1,500.50") to minor. */
export function parseMoneyToMinor(value: string): number | null {
  const cleaned = value.replace(/,/g, '').trim()
  const match = /^([+-]?)(\d+)(?:\.(\d{1,2}))?$/.exec(cleaned)
  if (!match) return null
  const [, sign, majorText, fractionText = ''] = match
  const minor =
    Number(majorText) * 100 + Number(fractionText.padEnd(2, '0') || '0')
  if (!Number.isSafeInteger(minor)) return null
  return sign === '-' ? -minor : minor
}

export function minorToInput(minor: number): string {
  const sign = minor < 0 ? '-' : ''
  const absolute = Math.abs(Math.trunc(minor))
  const major = Math.floor(absolute / 100)
  const cents = String(absolute % 100).padStart(2, '0')
  return `${sign}${major}.${cents}`
}

/** Time zones offered in setup/settings (backend validates IANA names). */
export const COMPANY_TIMEZONES = [
  'Asia/Karachi',
  'Asia/Dubai',
  'Asia/Kolkata',
  'Asia/Dhaka',
  'Europe/London',
  'UTC',
] as const

export function todayIso(): string {
  const now = new Date()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${now.getFullYear()}-${month}-${day}`
}

export function currentMonth(): string {
  return todayIso().slice(0, 7)
}

export function monthLabel(month: string): string {
  const [yearText, monthText] = month.split('-')
  const year = Number(yearText)
  const monthIndex = Number(monthText) - 1
  if (!year || monthIndex < 0 || monthIndex > 11) return month
  return new Date(year, monthIndex, 1).toLocaleDateString('en-GB', {
    month: 'long',
    year: 'numeric',
  })
}

export const WEEKDAYS = [
  'Sunday',
  'Monday',
  'Tuesday',
  'Wednesday',
  'Thursday',
  'Friday',
  'Saturday',
] as const
