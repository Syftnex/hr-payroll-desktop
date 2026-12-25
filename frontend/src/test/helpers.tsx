import type { ReactElement } from 'react'
import { render } from '@testing-library/react'
import { ThemeProvider, ToastProvider } from '@syftnex/ui'
import { vi } from 'vitest'
import type {
  Company,
  DashboardData,
  Employee,
  PayrollRun,
  SessionResponse,
  User,
} from '../services/api'

export const companyFixture: Company = {
  id: 1,
  name: 'Northwind Traders',
  address: null,
  phone: null,
  email: null,
  currency: 'PKR',
  timezone: 'Asia/Karachi',
  working_days: [1, 2, 3, 4, 5],
  unpaid_divisor_days: 26,
  auto_lock_minutes: 15,
  payroll_period: 'monthly',
  has_logo: false,
  logo_url: null,
}

export const adminFixture: User = {
  id: 1,
  username: 'admin',
  display_name: 'Sarah Khan',
  role: 'admin',
  permissions: [
    'payroll.view',
    'payroll.finalize',
    'payroll.adjust',
    'payroll.payment',
    'company.settings',
    'backup.create',
  ],
}

export const sessionFixture: SessionResponse = {
  token: 'test-token',
  user: adminFixture,
  company: companyFixture,
}

export const employeeFixture: Employee = {
  id: 7,
  code: 'EMP-007',
  name: 'Priya Sharma',
  phone: null,
  email: null,
  joining_date: '2026-01-05',
  department: 'Operations',
  designation: 'Coordinator',
  status: 'active',
  salary_basis: 'monthly',
  cnic: null,
  address: null,
  bank_details: null,
  emergency_contact: null,
}

export const dashboardFixture: DashboardData = {
  active_employees: 3,
  employee_limit: 10,
  present_today: 2,
  on_leave_today: 1,
  pending_leave: 0,
  latest_payroll: {
    month: '2026-11',
    status: 'finalized',
    currency: 'PKR',
    net_minor: 45000000,
  },
  setup_complete: true,
  backup_due: false,
}

export function payrollRunFixture(
  overrides: Partial<PayrollRun> = {},
): PayrollRun {
  return {
    id: 11,
    month: '2026-12',
    status: 'draft',
    unpaid_divisor_days: 26,
    currency: 'PKR',
    warnings: [],
    lines: [
      {
        id: 101,
        employee_id: 7,
        employee_name: 'Priya Sharma',
        code: 'EMP-007',
        basic_minor: 15000000,
        gross_minor: 15000000,
        deductions_minor: 0,
        net_minor: 15000000,
        unpaid_days: 0,
        components: [],
        paid_status: 'unpaid',
        paid_date: null,
        payment_reference: null,
      },
    ],
    totals: {
      gross_minor: 15000000,
      deductions_minor: 0,
      net_minor: 15000000,
    },
    adjustments: [],
    ...overrides,
  }
}

export interface MockRoute {
  status?: number
  body: unknown
}

export interface RecordedCall {
  method: string
  path: string
  body: unknown
  headers: Record<string, string>
  credentials: string | undefined
}

/**
 * Mock the backend at the fetch boundary so the real api.ts client
 * (auth headers, runtime response validation, error mapping) runs in
 * every component test. Routes are keyed "METHOD /path" without the
 * /api prefix or query string; a route may be a function for
 * stateful sequences. Unmatched calls return a 404 problem body so a
 * missing mock fails loudly instead of hanging.
 */
export function mockApi(
  routes: Record<string, MockRoute | ((call: RecordedCall) => MockRoute)>,
): { calls: RecordedCall[] } {
  const calls: RecordedCall[] = []
  const fetchMock = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      const method = init?.method ?? 'GET'
      const path = url.replace(/^\/api/, '').split('?')[0] ?? url
      const call: RecordedCall = {
        method,
        path,
        body:
          typeof init?.body === 'string' && init.body
            ? (JSON.parse(init.body) as unknown)
            : undefined,
        headers: (init?.headers ?? {}) as Record<string, string>,
        credentials: init?.credentials,
      }
      calls.push(call)
      const route = routes[`${method} ${path}`]
      const resolved = typeof route === 'function' ? route(call) : route
      const status = resolved?.status ?? (resolved ? 200 : 404)
      const body = resolved?.body ?? {
        detail: `No mock for ${method} ${path}`,
        code: 'not_mocked',
      }
      return new Response(JSON.stringify(body), {
        status,
        headers: { 'Content-Type': 'application/json' },
      })
    },
  )
  vi.stubGlobal('fetch', fetchMock)
  return { calls }
}

export function renderWithProviders(ui: ReactElement) {
  return render(
    <div data-sx-ui="">
      <ThemeProvider storageKey="syftnex-hr-payroll-theme-test">
        <ToastProvider position="bottom-end">{ui}</ToastProvider>
      </ThemeProvider>
    </div>,
  )
}
