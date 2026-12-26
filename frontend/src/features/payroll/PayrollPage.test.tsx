import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { PayrollPage } from './PayrollPage'
import {
  companyFixture,
  mockApi,
  payrollRunFixture,
  renderWithProviders,
} from '../../test/helpers'

const attendanceBody = {
  month: '2026-12',
  items: [
    {
      employee_id: 7,
      employee_name: 'Priya Sharma',
      present: 20,
      absent: 0,
      half_day: 0,
      leave: 0,
      holiday: 2,
    },
  ],
}

function mockPayroll() {
  return mockApi({
    'GET /payroll': { body: { items: [] } },
    'GET /attendance/monthly': { body: attendanceBody },
    'POST /payroll': { body: payrollRunFixture() },
    'POST /payroll/11/finalize': { body: { ok: true } },
    'GET /payroll/11': {
      body: payrollRunFixture({ status: 'finalized' }),
    },
  })
}

async function walkToFinalize(user: ReturnType<typeof userEvent.setup>) {
  await user.click(
    await screen.findByRole('button', { name: 'Create payroll run' }),
  )
  // Attendance step: wait for the summary, then continue.
  expect(
    (await screen.findAllByText('Review attendance')).length,
  ).toBeGreaterThan(0)
  await waitFor(() =>
    expect(screen.queryByText(/Loading attendance summary/)).toBeNull(),
  )
  await user.click(screen.getByRole('button', { name: 'Continue' }))
  // Inputs step creates the draft.
  await user.click(
    await screen.findByRole('button', { name: 'Create draft & preview' }),
  )
  // Preview step shows the line and totals.
  expect(await screen.findByText('Priya Sharma')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Continue' }))
  expect(
    (await screen.findAllByText('Finalize payroll')).length,
  ).toBeGreaterThan(0)
}

describe('PayrollPage stepper', () => {
  it('creates a draft, previews it and finalizes after confirmation', async () => {
    const user = userEvent.setup()
    const { calls } = mockPayroll()
    renderWithProviders(
      <PayrollPage
        company={companyFixture}
        canFinalize
        canAdjust
        canRecordPayment
      />,
    )
    await walkToFinalize(user)

    // Finalize is blocked until the confirmation is ticked.
    await user.click(
      screen.getByRole('button', { name: 'Finalize & continue' }),
    )
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Tick the confirmation to finalize.',
    )
    expect(calls.some((call) => call.path === '/payroll/11/finalize')).toBe(
      false,
    )

    await user.click(
      screen.getByLabelText(/I understand a finalized run becomes read-only/),
    )
    await user.click(
      screen.getByRole('button', { name: 'Finalize & continue' }),
    )

    // Lands on the Payslips step with the finalized run reloaded.
    expect(
      await screen.findByRole('button', {
        name: 'Download payslip for Priya Sharma',
      }),
    ).toBeInTheDocument()
    const finalize = calls.find((call) => call.path === '/payroll/11/finalize')
    expect(finalize?.method).toBe('POST')
    expect(finalize?.body).toEqual({
      confirm: true,
      warnings_acknowledged: false,
    })
    const create = calls.find(
      (call) => call.method === 'POST' && call.path === '/payroll',
    )
    expect(create?.body).toMatchObject({ unpaid_divisor_days: 26 })
  })

  it('blocks finalizing without the payroll.finalize permission', async () => {
    const user = userEvent.setup()
    const { calls } = mockPayroll()
    renderWithProviders(<PayrollPage company={companyFixture} />)
    await walkToFinalize(user)
    expect(
      screen.getByText(/Your role does not include finalizing payroll/),
    ).toBeInTheDocument()
    await user.click(
      screen.getByRole('button', { name: 'Finalize & continue' }),
    )
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Your role does not include finalizing payroll.',
    )
    expect(calls.some((call) => call.path === '/payroll/11/finalize')).toBe(
      false,
    )
  })
})
