import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { UpgradeDialog } from './UpgradeDialog'
import { renderWithProviders } from '../test/helpers'

describe('UpgradeDialog', () => {
  it('lists what the full product adds and closes on Not now', async () => {
    const user = userEvent.setup()
    const onOpenChange = vi.fn()
    renderWithProviders(<UpgradeDialog open onOpenChange={onOpenChange} />)
    expect(
      await screen.findByText('Upgrade to Syftnex HR & Payroll'),
    ).toBeInTheDocument()
    expect(screen.getByText(/up to 10 active employees/)).toBeInTheDocument()
    expect(
      screen.getByText('Employee self-service (ESS) portal'),
    ).toBeInTheDocument()
    expect(screen.getByText('Unlimited employees & cloud')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Not now' }))
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('opens the product page in a new tab on Upgrade', async () => {
    const user = userEvent.setup()
    const open = vi.spyOn(window, 'open').mockImplementation(() => null)
    renderWithProviders(<UpgradeDialog open onOpenChange={vi.fn()} />)
    await user.click(await screen.findByRole('button', { name: 'Upgrade' }))
    expect(open).toHaveBeenCalledWith(
      'https://syftnex.com/product/hr-payroll/',
      '_blank',
      'noopener,noreferrer',
    )
  })

  it('renders nothing when closed', () => {
    const { container } = renderWithProviders(
      <UpgradeDialog open={false} onOpenChange={vi.fn()} />,
    )
    // Native <dialog> content stays in the DOM but closed/hidden.
    expect(container.querySelector('dialog')?.open ?? false).toBe(false)
    expect(
      screen.queryByText('Upgrade to Syftnex HR & Payroll'),
    ).not.toBeVisible()
  })
})
