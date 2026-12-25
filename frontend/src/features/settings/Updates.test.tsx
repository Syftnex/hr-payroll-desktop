import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { Updates } from './Updates'
import { mockApi, renderWithProviders } from '../../test/helpers'

describe('Updates', () => {
  it('shows the version and a check button, without technical detail', async () => {
    const { calls } = mockApi({
      'GET /update/status': {
        body: {
          current_version: '0.1.4',
          public_key_configured: false,
          staged_version: null,
          staged_at: null,
        },
      },
      'POST /update/check-online': { body: { requested: true } },
    })
    renderWithProviders(<Updates />)
    expect(await screen.findByText(/HR Payroll 0\.1\.4/)).toBeInTheDocument()
    expect(screen.queryByText(/signing key/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/update package/i)).not.toBeInTheDocument()
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Check for updates' }))
    expect(calls).toContainEqual(
      expect.objectContaining({ method: 'POST', path: '/update/check-online' }),
    )
  })
})
