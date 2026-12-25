import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { LoginPage, SetupWizard } from './AuthPages'
import {
  mockApi,
  renderWithProviders,
  sessionFixture,
} from '../../test/helpers'

describe('LoginPage', () => {
  it('signs in and hands the session to the app', async () => {
    const user = userEvent.setup()
    const { calls } = mockApi({
      'POST /auth/login': { body: sessionFixture },
    })
    const onLogin = vi.fn()
    renderWithProviders(
      <LoginPage
        companyName="Northwind Traders"
        notice={null}
        onLogin={onLogin}
      />,
    )
    await user.type(screen.getByLabelText(/Username/), ' admin ')
    await user.type(screen.getByLabelText(/Password/), 'correct-password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    await waitFor(() => expect(onLogin).toHaveBeenCalledOnce())
    expect(onLogin.mock.calls[0]?.[0]).toMatchObject({ token: 'test-token' })
    expect(calls[0]?.body).toEqual({
      username: 'admin',
      password: 'correct-password',
    })
  })

  it('shows the server error on a failed sign-in', async () => {
    const user = userEvent.setup()
    mockApi({
      'POST /auth/login': {
        status: 401,
        body: { detail: 'Invalid username or password', code: 'bad_login' },
      },
    })
    const onLogin = vi.fn()
    renderWithProviders(
      <LoginPage companyName={null} notice={null} onLogin={onLogin} />,
    )
    await user.type(screen.getByLabelText(/Username/), 'admin')
    await user.type(screen.getByLabelText(/Password/), 'wrong-password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Invalid username or password',
    )
    expect(onLogin).not.toHaveBeenCalled()
  })
})

describe('SetupWizard', () => {
  it('validates the administrator step before advancing', async () => {
    const user = userEvent.setup()
    mockApi({})
    renderWithProviders(<SetupWizard onComplete={vi.fn()} />)
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    expect(
      (await screen.findAllByText(/Enter the administrator name\./))[0],
    ).toBeInTheDocument()
    expect(
      screen.getAllByText(/Password must be at least 8 characters\./)[0],
    ).toBeInTheDocument()
  })

  it('rejects mismatched passwords', async () => {
    const user = userEvent.setup()
    mockApi({})
    renderWithProviders(<SetupWizard onComplete={vi.fn()} />)
    await user.type(screen.getByLabelText(/Administrator name/), 'Sarah Khan')
    await user.type(screen.getByLabelText(/Username/), 'admin')
    await user.type(screen.getByLabelText(/^Password/), 'long-password')
    await user.type(screen.getByLabelText(/Confirm password/), 'other-password')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    expect(
      (await screen.findAllByText(/Passwords do not match\./))[0],
    ).toBeInTheDocument()
  })

  it('walks all three steps and creates the company', async () => {
    const user = userEvent.setup()
    const { calls } = mockApi({
      'POST /setup': { body: sessionFixture },
    })
    const onComplete = vi.fn()
    renderWithProviders(<SetupWizard onComplete={onComplete} />)

    await user.type(screen.getByLabelText(/Administrator name/), 'Sarah Khan')
    await user.type(screen.getByLabelText(/Username/), 'admin')
    await user.type(screen.getByLabelText(/^Password/), 'long-password')
    await user.type(screen.getByLabelText(/Confirm password/), 'long-password')
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    await user.type(
      await screen.findByLabelText(/Company name/),
      'Northwind Traders',
    )
    await user.click(screen.getByRole('button', { name: 'Continue' }))

    const confirm = await screen.findByLabelText(
      /I understand company data is stored locally/,
    )
    await user.click(confirm)
    await user.click(screen.getByRole('button', { name: 'Create company' }))

    await waitFor(() => expect(onComplete).toHaveBeenCalledOnce())
    expect(calls).toHaveLength(1)
    expect(calls[0]?.path).toBe('/setup')
    expect(calls[0]?.body).toMatchObject({
      admin_name: 'Sarah Khan',
      username: 'admin',
      company_name: 'Northwind Traders',
      currency: 'PKR',
      timezone: 'Asia/Karachi',
      working_days: [1, 2, 3, 4, 5],
      data_dir_confirmed: true,
    })
  })
})
