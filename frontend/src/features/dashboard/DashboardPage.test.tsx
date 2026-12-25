import { screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { DashboardPage } from './DashboardPage'
import {
  companyFixture,
  dashboardFixture,
  employeeFixture,
  mockApi,
  renderWithProviders,
} from '../../test/helpers'

function mockDashboard(netMinor: number | null) {
  mockApi({
    'GET /dashboard': {
      body: {
        ...dashboardFixture,
        latest_payroll: {
          month: '2026-11',
          status: 'finalized',
          currency: 'PKR',
          net_minor: netMinor,
        },
      },
    },
    'GET /employees': {
      body: { items: [employeeFixture], active_count: 1, limit: 10 },
    },
  })
}

describe('DashboardPage permission gating', () => {
  it('hides the payroll net total when the backend sends null', async () => {
    mockDashboard(null)
    renderWithProviders(
      <DashboardPage company={companyFixture} onNavigate={vi.fn()} />,
    )
    expect(await screen.findByText('Net payable')).toBeInTheDocument()
    // The amount must not appear anywhere; the cell renders an em dash.
    expect(screen.queryByText(/450,000/)).not.toBeInTheDocument()
    expect(screen.getAllByText('—').length).toBeGreaterThan(0)
  })

  it('shows the payroll net total when the backend sends it', async () => {
    mockDashboard(45000000)
    renderWithProviders(
      <DashboardPage company={companyFixture} onNavigate={vi.fn()} />,
    )
    expect(await screen.findByText(/450,000\.00/)).toBeInTheDocument()
  })

  it('tells operators to ask an administrator when a backup is due', async () => {
    mockApi({
      'GET /dashboard': {
        body: { ...dashboardFixture, backup_due: true, last_backup_at: null },
      },
      'GET /employees': {
        body: { items: [], active_count: 0, limit: 10 },
      },
    })
    renderWithProviders(
      <DashboardPage
        company={companyFixture}
        isAdmin={false}
        onNavigate={vi.fn()}
      />,
    )
    expect(
      await screen.findByText(/Ask an administrator to download a backup/),
    ).toBeInTheDocument()
  })
})
