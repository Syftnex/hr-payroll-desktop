import { describe, expect, it, vi } from 'vitest'
import { toast } from '@syftnex/ui'
import { tableCsvExport } from './tableExport'

vi.mock('@syftnex/ui', () => ({ toast: { success: vi.fn() } }))

describe('tableCsvExport', () => {
  it('downloads a named CSV and confirms with a toast', () => {
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => {})
    URL.createObjectURL = vi.fn(() => 'blob:export')
    URL.revokeObjectURL = vi.fn()

    tableCsvExport<{ name: string }>('audit-log.csv')({
      rows: [{ name: 'Sarah' }],
      columns: [
        {
          id: 'name',
          header: 'Name',
          headerLabel: 'Name',
          accessor: (row) => row.name,
        },
      ],
      selectedOnly: false,
    })

    expect(click).toHaveBeenCalled()
    expect(toast.success).toHaveBeenCalledWith('audit-log.csv downloaded.')
  })
})
