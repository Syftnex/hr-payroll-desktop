import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { SettingsPage } from './SettingsPage'
import {
  adminFixture,
  companyFixture,
  mockApi,
  renderWithProviders,
} from '../../test/helpers'

function mockSettings() {
  return mockApi({
    'PUT /company': {
      body: { ...companyFixture, unpaid_leave_day_count: 'calendar' },
    },
    'GET /leave-categories': { body: { items: [] } },
    'GET /holidays': { body: { items: [] } },
    'GET /backup/status': {
      body: {
        last_backup_at: null,
        backup_due: false,
        due_after_days: 7,
        days_since_backup: null,
        scheduled_enabled: false,
        destination_configured: false,
      },
    },
    'GET /backup/config': {
      body: { interval_days: 7, destination_dir: null, enabled: false },
    },
  })
}

describe('SettingsPage unpaid leave counting', () => {
  it('defaults to working days when the backend omits the field', async () => {
    mockSettings()
    renderWithProviders(
      <SettingsPage
        company={companyFixture}
        user={adminFixture}
        shellVariant="grouped"
        onShellVariantChange={vi.fn()}
        onCompanyChange={vi.fn()}
        onLogout={vi.fn()}
      />,
    )
    expect(await screen.findByLabelText('Working days only')).toBeChecked()
    expect(screen.getByLabelText('Calendar days')).not.toBeChecked()
  })

  it('saves calendar-day counting through the company settings API', async () => {
    const user = userEvent.setup()
    const { calls } = mockSettings()
    const onCompanyChange = vi.fn()
    renderWithProviders(
      <SettingsPage
        company={companyFixture}
        user={adminFixture}
        shellVariant="grouped"
        onShellVariantChange={vi.fn()}
        onCompanyChange={onCompanyChange}
        onLogout={vi.fn()}
      />,
    )
    await user.click(await screen.findByLabelText('Calendar days'))
    await user.click(
      screen.getByRole('button', { name: 'Save company settings' }),
    )
    await waitFor(() => expect(onCompanyChange).toHaveBeenCalledOnce())
    const put = calls.find(
      (call) => call.method === 'PUT' && call.path === '/company',
    )
    expect(put?.body).toMatchObject({ unpaid_leave_day_count: 'calendar' })
    expect(onCompanyChange.mock.calls[0]?.[0]).toMatchObject({
      unpaid_leave_day_count: 'calendar',
    })
  })
})
