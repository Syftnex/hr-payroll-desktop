import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { EmployeeFormPage, parseEmployeeRoute } from './EmployeeFormPage'
import {
  employeeFixture,
  mockApi,
  renderWithProviders,
} from '../../test/helpers'

describe('employee routes', () => {
  it('parses list, new and edit hashes', () => {
    expect(parseEmployeeRoute('#employees')).toEqual({ kind: 'list' })
    expect(parseEmployeeRoute('#employees/new')).toEqual({ kind: 'new' })
    expect(parseEmployeeRoute('#employees/7/edit')).toEqual({
      kind: 'edit',
      id: 7,
    })
    expect(parseEmployeeRoute('#payroll')).toBeNull()
  })
})

describe('EmployeeFormPage', () => {
  it('requires a name and does not call the API without one', async () => {
    const user = userEvent.setup()
    const { calls } = mockApi({})
    const onBack = vi.fn()
    renderWithProviders(
      <EmployeeFormPage route={{ kind: 'new' }} onBack={onBack} />,
    )
    await user.click(screen.getByRole('button', { name: 'Add employee' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Employee name is required.',
    )
    expect(calls).toHaveLength(0)
    expect(onBack).not.toHaveBeenCalled()
  })

  it('creates an employee with trimmed values and null optionals', async () => {
    const user = userEvent.setup()
    const { calls } = mockApi({
      'POST /employees': { body: employeeFixture },
    })
    const onBack = vi.fn()
    renderWithProviders(
      <EmployeeFormPage route={{ kind: 'new' }} onBack={onBack} />,
    )
    await user.type(screen.getByLabelText(/Full name/), '  Priya Sharma  ')
    await user.type(screen.getByLabelText(/Department/), 'Operations')
    await user.click(screen.getByRole('button', { name: 'Add employee' }))
    await waitFor(() => expect(onBack).toHaveBeenCalledOnce())
    expect(calls).toHaveLength(1)
    expect(calls[0]?.method).toBe('POST')
    expect(calls[0]?.path).toBe('/employees')
    expect(calls[0]?.body).toMatchObject({
      name: 'Priya Sharma',
      department: 'Operations',
      code: null,
      email: null,
      status: 'active',
      salary_basis: 'monthly',
    })
  })

  it('shows the server error and stays on the form', async () => {
    const user = userEvent.setup()
    mockApi({
      'POST /employees': {
        status: 409,
        body: { detail: 'Employee limit reached', code: 'limit' },
      },
    })
    const onBack = vi.fn()
    renderWithProviders(
      <EmployeeFormPage route={{ kind: 'new' }} onBack={onBack} />,
    )
    await user.type(screen.getByLabelText(/Full name/), 'Priya Sharma')
    await user.click(screen.getByRole('button', { name: 'Add employee' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Employee limit reached',
    )
    expect(onBack).not.toHaveBeenCalled()
  })

  it('loads an existing employee and saves with PUT', async () => {
    const user = userEvent.setup()
    const { calls } = mockApi({
      'GET /employees/7': { body: employeeFixture },
      'PUT /employees/7': { body: employeeFixture },
    })
    const onBack = vi.fn()
    renderWithProviders(
      <EmployeeFormPage route={{ kind: 'edit', id: 7 }} onBack={onBack} />,
    )
    const name = await screen.findByLabelText(/Full name/)
    await waitFor(() => expect(name).toHaveValue('Priya Sharma'))
    await user.clear(screen.getByLabelText(/Designation/))
    await user.type(screen.getByLabelText(/Designation/), 'Manager')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(onBack).toHaveBeenCalledOnce())
    const put = calls.find((call) => call.method === 'PUT')
    expect(put?.path).toBe('/employees/7')
    expect(put?.body).toMatchObject({ designation: 'Manager' })
  })
})
