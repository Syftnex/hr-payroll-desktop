import { useState } from 'react'
import { tableCsvExport } from '../../shared/tableExport'
import {
  Button,
  DataTable,
  DatePicker,
  EmptyState,
  ErrorState,
  FormField,
  Grid,
  Input,
  PageSection,
  Stack,
  toast,
} from '@syftnex/ui'
import { api, errorMessage, todayIso } from '../../services/api'
import type { Holiday } from '../../services/api'
import { FormDialog, useLoad } from '../../shared/ui'
import type { ConfirmState } from '../../shared/ui'

export function Holidays({
  isAdmin,
  setConfirm,
}: {
  isAdmin: boolean
  setConfirm: (state: ConfirmState | null) => void
}) {
  const [formOpen, setFormOpen] = useState(false)
  const [date, setDate] = useState(todayIso())
  const [name, setName] = useState('')

  const holidays = useLoad<{ items: Holiday[] }>(() => api('/holidays'), [])
  const items: Holiday[] = holidays.data?.items ?? []

  async function submit() {
    if (!date) throw new Error('Select a holiday date.')
    if (!name.trim()) throw new Error('Holiday name is required.')
    await api('/holidays', {
      method: 'POST',
      body: { date, name: name.trim() },
    })
    toast.success(`Holiday “${name.trim()}” added for ${date}.`)
    holidays.reload()
  }

  return (
    <PageSection
      title="Public & company holidays"
      actions={
        isAdmin ? (
          <Button
            type="button"
            variant="secondary"
            onClick={() => {
              setDate(todayIso())
              setName('')
              setFormOpen(true)
            }}
          >
            Add holiday
          </Button>
        ) : undefined
      }
    >
      <Stack>
        <DataTable
          variant="listing"
          label="Public and company holidays"
          onExport={tableCsvExport('holidays.csv')}
          data={items}
          getRowId={(holiday) => String(holiday.id)}
          loading={holidays.loading && !holidays.data}
          error={
            holidays.error && !holidays.data ? (
              <ErrorState>{errorMessage(holidays.error)}</ErrorState>
            ) : undefined
          }
          emptyContent={
            <EmptyState>
              No holidays entered. Weekly holidays come from the working days
              above.
            </EmptyState>
          }
          defaultPagination={{ pageIndex: 0, pageSize: 25 }}
          pageSizeOptions={[10, 25, 50]}
          columns={[
            {
              id: 'date',
              header: 'Date',
              headerLabel: 'Date',
              accessor: (holiday) => holiday.date,
              filter: { type: 'date' },
              cell: ({ row: holiday }) => holiday.date,
            },
            {
              id: 'name',
              header: 'Name',
              headerLabel: 'Name',
              accessor: (holiday) => holiday.name,
              filter: { type: 'text' },
              cell: ({ row: holiday }) => holiday.name,
            },
          ]}
          {...(isAdmin
            ? {
                renderRowActions: (holiday: Holiday) => (
                  <Button
                    type="button"
                    variant="quiet"
                    aria-label={`Delete holiday ${holiday.name} on ${holiday.date}`}
                    onClick={() =>
                      setConfirm({
                        title: `Delete “${holiday.name}”?`,
                        body: `The holiday on ${holiday.date} will be removed. Attendance already marked as holiday is not changed.`,
                        confirmLabel: 'Delete holiday',
                        danger: true,
                        onConfirm: async () => {
                          await api(`/holidays/${holiday.id}`, {
                            method: 'DELETE',
                          })
                          toast.success(`Holiday “${holiday.name}” deleted.`)
                          holidays.reload()
                        },
                      })
                    }
                  >
                    Delete
                  </Button>
                ),
              }
            : {})}
        />
      </Stack>
      <FormDialog
        open={formOpen}
        title="Add holiday"
        submitLabel="Add holiday"
        onClose={() => setFormOpen(false)}
        onSubmit={submit}
      >
        <Grid>
          <DatePicker
            label="Date"
            required
            value={date || null}
            onValueChange={(value) => setDate(value ?? '')}
          />
          <FormField label="Holiday name">
            <Input
              required
              value={name}
              placeholder="e.g. Eid-ul-Fitr"
              onChange={(event) => setName(event.target.value)}
            />
          </FormField>
        </Grid>
      </FormDialog>
    </PageSection>
  )
}
