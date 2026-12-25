import { describe, expect, it, vi } from 'vitest'
import { toast } from '@syftnex/ui'
import {
  ApiError,
  api,
  apiDownload,
  formatMoney,
  getToken,
  hasPermission,
  parseApiResponse,
  parseMoneyToMinor,
  savedViewsKeyFor,
  setCurrentUserId,
  setToken,
} from './api'
import type { Company, DashboardData } from './api'
import {
  adminFixture,
  companyFixture,
  dashboardFixture,
  mockApi,
} from '../test/helpers'

describe('token storage', () => {
  it('keeps the token in memory only, never in web storage', () => {
    sessionStorage.setItem('syftnex-hr-payroll-token', 'legacy-token')
    setToken('secret-token')
    expect(getToken()).toBe('secret-token')
    // The legacy sessionStorage copy is purged, not refreshed: the
    // HttpOnly cookie is the persisted credential now.
    expect(sessionStorage.getItem('syftnex-hr-payroll-token')).toBeNull()
    expect(localStorage.getItem('syftnex-hr-payroll-token')).toBeNull()
    setToken(null)
    expect(getToken()).toBeNull()
    expect(sessionStorage.getItem('syftnex-hr-payroll-token')).toBeNull()
  })

  it('sends Bearer, CSRF header and same-origin credentials', async () => {
    const { calls } = mockApi({
      'GET /dashboard': { body: dashboardFixture },
    })
    setToken('secret-token')
    const data = await api<DashboardData>('/dashboard')
    expect(data.active_employees).toBe(3)
    expect(calls[0]?.headers.Authorization).toBe('Bearer secret-token')
    expect(calls[0]?.headers['X-HRPayroll-Request']).toBe('1')
    expect(calls[0]?.credentials).toBe('same-origin')
  })

  it('sends the CSRF header with cookie-only auth (after reload)', async () => {
    const { calls } = mockApi({
      'POST /holidays': { body: { id: 1, date: '2026-12-25', name: 'Break' } },
    })
    setToken(null)
    await api('/holidays', {
      method: 'POST',
      body: { date: '2026-12-25', name: 'Break' },
    })
    expect(calls[0]?.headers.Authorization).toBeUndefined()
    expect(calls[0]?.headers['X-HRPayroll-Request']).toBe('1')
    expect(calls[0]?.credentials).toBe('same-origin')
  })

  it('clears the token on a 401 response', async () => {
    mockApi({
      'GET /dashboard': {
        status: 401,
        body: { detail: 'Session expired', code: 'unauthorized' },
      },
    })
    setToken('secret-token')
    await expect(api('/dashboard')).rejects.toBeInstanceOf(ApiError)
    expect(getToken()).toBeNull()
  })
})

describe('runtime response validation', () => {
  it('accepts a well-formed dashboard response', () => {
    expect(
      parseApiResponse<DashboardData>('/dashboard', 'GET', dashboardFixture),
    ).toEqual(dashboardFixture)
  })

  it('rejects a dashboard response with a wrong-typed field', () => {
    expect(() =>
      parseApiResponse('/dashboard', 'GET', {
        ...dashboardFixture,
        active_employees: 'three',
      }),
    ).toThrowError(ApiError)
  })

  it('rejects a non-object response', () => {
    expect(() => parseApiResponse('/dashboard', 'GET', null)).toThrowError(
      ApiError,
    )
    expect(() => parseApiResponse('/dashboard', 'GET', 'ok')).toThrowError(
      ApiError,
    )
  })

  it('accepts a hidden (null) payroll net total', () => {
    const hidden = {
      ...dashboardFixture,
      latest_payroll: { ...dashboardFixture.latest_payroll, net_minor: null },
    }
    expect(parseApiResponse('/dashboard', 'GET', hidden)).toEqual(hidden)
  })

  it('tolerates a missing unpaid_leave_day_count but rejects a bogus one', () => {
    expect(
      parseApiResponse<Company>('/company', 'GET', companyFixture),
    ).toEqual(companyFixture)
    expect(
      parseApiResponse<Company>('/company', 'GET', {
        ...companyFixture,
        unpaid_leave_day_count: 'calendar',
      }).unpaid_leave_day_count,
    ).toBe('calendar')
    expect(() =>
      parseApiResponse('/company', 'GET', {
        ...companyFixture,
        unpaid_leave_day_count: 'fortnightly',
      }),
    ).toThrowError(ApiError)
  })
})

describe('permissions and saved views', () => {
  it('gates on the effective permission list when present', () => {
    expect(hasPermission(adminFixture, 'payroll.finalize')).toBe(true)
    expect(hasPermission(adminFixture, 'users.manage')).toBe(false)
    expect(hasPermission(null, 'payroll.view')).toBe(false)
  })

  it('scopes saved-view keys per user', () => {
    setCurrentUserId(42)
    expect(savedViewsKeyFor('employees')).toContain('u42')
    setCurrentUserId(null)
    expect(savedViewsKeyFor('employees')).toContain('uanon')
  })
})

describe('money formatting', () => {
  it('formats minor units without floating point', () => {
    expect(formatMoney(15000050, 'PKR')).toContain('150,000.50')
    expect(formatMoney(-12345, 'PKR')).toContain('-')
    expect(formatMoney(0, 'PKR')).toContain('0.00')
  })

  it('parses typed amounts to minor units', () => {
    expect(parseMoneyToMinor('150000')).toBe(15000000)
    expect(parseMoneyToMinor('1,500.50')).toBe(150050)
    expect(parseMoneyToMinor('abc')).toBeNull()
    expect(parseMoneyToMinor('1.234')).toBeNull()
  })
})

describe('downloads', () => {
  it('shows a success toast for every download/export', async () => {
    const success = vi.spyOn(toast, 'success').mockImplementation(() => '')
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response('code,name\nEMP-001,Sarah\n', {
            status: 200,
            headers: {
              'Content-Disposition': 'attachment; filename=employees.csv',
            },
          }),
      ),
    )
    URL.createObjectURL = vi.fn(() => 'blob:test')
    URL.revokeObjectURL = vi.fn()
    const result = await apiDownload('/employees/export.csv', 'employees.csv')
    expect(result.filename).toBe('employees.csv')
    expect(success).toHaveBeenCalledWith('employees.csv downloaded.')
    success.mockRestore()
  })
})
