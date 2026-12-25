import { useState } from 'react'
import { tableCsvExport } from '../../shared/tableExport'
import {
  Alert,
  Avatar,
  Button,
  Combobox,
  DataTable,
  DatePicker,
  FormField,
  Grid,
  Inline,
  Input,
  PageHeader,
  PageSection,
  Stack,
  StatusBadge,
  Textarea,
  toast,
} from '@syftnex/ui'
import {
  api,
  errorMessage,
  savedViewsKeyFor,
  todayIso,
} from '../../services/api'
import type {
  EmployeeList,
  LeaveCategory,
  LeaveRequest,
  LeaveStatus,
  LeaveSummaryItem,
} from '../../services/api'
import {
  ConfirmDialog,
  EmployeeCombobox,
  FormDialog,
  useLoad,
} from '../../shared/ui'
import type { ConfirmState } from '../../shared/ui'

function statusTone(status: LeaveStatus): 'warning' | 'success' | 'error' {
  if (status === 'approved') return 'success'
  if (status === 'rejected') return 'error'
  return 'warning'
}

function inclusiveDays(start: string, end: string): number {
  const startMs = Date.parse(start)
  const endMs = Date.parse(end)
  if (Number.isNaN(startMs) || Number.isNaN(endMs) || endMs < startMs) return 0
  return Math.round((endMs - startMs) / 86_400_000) + 1
}

export function LeavePage() {
  const [formOpen, setFormOpen] = useState(false)
  const [confirm, setConfirm] = useState<ConfirmState | null>(null)

  const [employeeId, setEmployeeId] = useState('')
  const [categoryId, setCategoryId] = useState('')
  const [startDate, setStartDate] = useState(todayIso())
  const [endDate, setEndDate] = useState(todayIso())
  const [days, setDays] = useState('1')
  const [notes, setNotes] = useState('')

  const requests = useLoad<{ items: LeaveRequest[] }>(() => api('/leave'), [])
  const summary = useLoad<{ items: LeaveSummaryItem[] }>(
    () => api('/leave/summary'),
    [],
  )
  const employees = useLoad<EmployeeList>(
    () => api('/employees?status=active'),
    [],
  )
  const categories = useLoad<{ items: LeaveCategory[] }>(
    () => api('/leave-categories'),
    [],
  )
  const categoryItems: LeaveCategory[] = categories.data?.items ?? []

  function openForm() {
    setEmployeeId(
      employees.data?.items[0] ? String(employees.data.items[0].id) : '',
    )
    setCategoryId(categoryItems[0] ? String(categoryItems[0].id) : '')
    setStartDate(todayIso())
    setEndDate(todayIso())
    setDays('1')
    setNotes('')
    setFormOpen(true)
  }

  async function submitLeave() {
    if (!employeeId) throw new Error('Select an employee.')
    if (!categoryId)
      throw new Error('Select a leave category. Add categories in Settings.')
    if (endDate < startDate)
      throw new Error('End date cannot be before the start date.')
    const parsedDays = Number(days)
    if (!Number.isFinite(parsedDays) || parsedDays <= 0)
      throw new Error('Days must be a positive number.')
    await api('/leave', {
      method: 'POST',
      body: {
        employee_id: Number(employeeId),
        category_id: Number(categoryId),
        start_date: startDate,
        end_date: endDate,
        days: parsedDays,
        notes: notes.trim() ? notes.trim() : null,
      },
    })
    toast.success('Leave request recorded as pending.')
    requests.reload()
    summary.reload()
  }

  function decide(request: LeaveRequest, action: 'approve' | 'reject') {
    setConfirm({
      title: `${action === 'approve' ? 'Approve' : 'Reject'} leave for ${request.employee_name}?`,
      body: `${request.category_name}, ${request.start_date} to ${request.end_date} (${request.days} day(s)).${
        action === 'approve'
          ? ' Approved unpaid leave is used as an input to payroll.'
          : ''
      }`,
      confirmLabel: action === 'approve' ? 'Approve leave' : 'Reject leave',
      danger: action === 'reject',
      onConfirm: async () => {
        await api(`/leave/${request.id}/${action}`, { method: 'POST' })
        toast.success(
          `Leave for ${request.employee_name} ${action === 'approve' ? 'approved' : 'rejected'}.`,
        )
        requests.reload()
        summary.reload()
      },
    })
  }

  return (
    <Stack>
      <PageHeader
        title="Leave"
        description="Record leave requests and approve or reject them. Categories are configured in Settings."
      >
        <Button type="button" variant="primary" onClick={openForm}>
          Record leave
        </Button>
      </PageHeader>

      {requests.error && requests.data ? (
        <Alert tone="error" role="alert">
          {errorMessage(requests.error)}
        </Alert>
      ) : null}

      <DataTable
        variant="listing"
        label="Leave requests"
        onExport={tableCsvExport('leave-requests.csv')}
        savedViewsKey={savedViewsKeyFor('leave-requests')}
        data={requests.data?.items ?? []}
        getRowId={(request) => String(request.id)}
        loading={requests.loading && !requests.data}
        error={
          requests.error && !requests.data
            ? errorMessage(requests.error)
            : undefined
        }
        emptyContent="No leave recorded yet."
        enableRowSelection={false}
        defaultPagination={{ pageIndex: 0, pageSize: 25 }}
        pageSizeOptions={[10, 25, 50]}
        columns={[
          {
            id: 'employee',
            size: 175,
            header: 'Employee',
            headerLabel: 'Employee',
            accessor: (request) => request.employee_name,
            filter: { type: 'text' },
            cell: ({ row: request }) => (
              <Inline>
                <Avatar name={request.employee_name} />
                <span>{request.employee_name}</span>
              </Inline>
            ),
          },
          {
            id: 'category',
            size: 120,
            header: 'Category',
            headerLabel: 'Category',
            accessor: (request) => request.category_name,
            filter: {
              type: 'multi',
              options: categoryItems.map((category) => ({
                value: category.name,
                label: category.name,
              })),
            },
          },
          {
            id: 'from',
            size: 120,
            header: 'From',
            headerLabel: 'From',
            accessor: (request) => request.start_date,
            filter: { type: 'date' },
          },
          {
            id: 'to',
            size: 120,
            header: 'To',
            headerLabel: 'To',
            accessor: (request) => request.end_date,
            filter: { type: 'date' },
          },
          {
            id: 'days',
            size: 95,
            header: 'Days',
            headerLabel: 'Days',
            align: 'end',
            accessor: (request) => request.days,
            filter: { type: 'number' },
          },
          {
            id: 'notes',
            size: 115,
            header: 'Notes',
            headerLabel: 'Notes',
            accessor: (request) => request.notes ?? '',
            cell: ({ row: request }) => request.notes ?? '—',
          },
          {
            id: 'status',
            size: 120,
            header: 'Status',
            headerLabel: 'Status',
            accessor: (request) => request.status,
            filter: {
              type: 'multi',
              options: [
                { value: 'pending', label: 'Pending' },
                { value: 'approved', label: 'Approved' },
                { value: 'rejected', label: 'Rejected' },
              ],
            },
            cell: ({ row: request }) => (
              <StatusBadge tone={statusTone(request.status)}>
                {request.status}
              </StatusBadge>
            ),
          },
        ]}
        renderRowActions={(request) =>
          request.status === 'pending' ? (
            <Inline>
              <Button
                type="button"
                variant="quiet"
                aria-label={`Approve leave for ${request.employee_name}`}
                onClick={() => decide(request, 'approve')}
              >
                Approve
              </Button>
              <Button
                type="button"
                variant="quiet"
                aria-label={`Reject leave for ${request.employee_name}`}
                onClick={() => decide(request, 'reject')}
              >
                Reject
              </Button>
            </Inline>
          ) : (
            <span>Decided</span>
          )
        }
      />

      <PageSection title="Leave summary">
        <Stack>
          {summary.error && summary.data ? (
            <Alert tone="error" role="alert">
              {errorMessage(summary.error)}
            </Alert>
          ) : null}
          <DataTable
            variant="listing"
            label="Leave summary"
            onExport={tableCsvExport('leave-summary.csv')}
            data={summary.data?.items ?? []}
            getRowId={(item) => `${item.employee_id}-${item.category_name}`}
            loading={summary.loading && !summary.data}
            error={
              summary.error && !summary.data
                ? errorMessage(summary.error)
                : undefined
            }
            emptyContent="No approved leave to summarise yet."
            enableRowSelection={false}
            defaultPagination={{ pageIndex: 0, pageSize: 25 }}
            pageSizeOptions={[10, 25, 50]}
            columns={[
              {
                id: 'employee',
                header: 'Employee',
                headerLabel: 'Employee',
                accessor: (item) => item.employee_name,
                filter: { type: 'text' },
              },
              {
                id: 'category',
                header: 'Category',
                headerLabel: 'Category',
                accessor: (item) => item.category_name,
                filter: {
                  type: 'multi',
                  options: categoryItems.map((category) => ({
                    value: category.name,
                    label: category.name,
                  })),
                },
              },
              {
                id: 'days',
                header: 'Days',
                headerLabel: 'Days',
                align: 'end',
                accessor: (item) => item.days,
                filter: { type: 'number' },
              },
            ]}
          />
        </Stack>
      </PageSection>

      <FormDialog
        open={formOpen}
        title="Record leave"
        submitLabel="Record leave"
        onClose={() => setFormOpen(false)}
        onSubmit={submitLeave}
      >
        <Stack>
          <Grid>
            <EmployeeCombobox
              employees={employees.data?.items ?? []}
              value={employeeId}
              onChange={setEmployeeId}
              required
              placeholder="Select employee"
              loading={employees.loading && !employees.data}
            />
            <Combobox
              label="Category"
              required
              placeholder="Select category"
              options={categoryItems.map((category) => ({
                value: String(category.id),
                label: category.name,
                description: category.is_paid ? 'paid' : 'unpaid',
              }))}
              value={categoryId || null}
              onValueChange={(next) => setCategoryId(next ?? '')}
              noResultsText="No leave categories match."
            />
            <DatePicker
              label="Start date"
              required
              clearable={false}
              value={startDate}
              onValueChange={(value) => {
                if (!value) return
                setStartDate(value)
                setDays(String(inclusiveDays(value, endDate) || 1))
              }}
            />
            <DatePicker
              label="End date"
              required
              clearable={false}
              value={endDate}
              onValueChange={(value) => {
                if (!value) return
                setEndDate(value)
                setDays(String(inclusiveDays(startDate, value) || 1))
              }}
            />
            <FormField
              label="Days"
              description="Adjust for half days or non-working days in the range."
            >
              <Input
                required
                inputMode="decimal"
                value={days}
                onChange={(event) => setDays(event.target.value)}
              />
            </FormField>
          </Grid>
          <FormField label="Notes">
            <Textarea
              rows={2}
              value={notes}
              onChange={(event) => setNotes(event.target.value)}
            />
          </FormField>
          {categoryItems.length === 0 ? (
            <p>
              <small>
                No leave categories exist yet. Add Annual, Casual, Sick and
                Unpaid categories in Settings first.
              </small>
            </p>
          ) : null}
        </Stack>
      </FormDialog>
      <ConfirmDialog state={confirm} onClose={() => setConfirm(null)} />
    </Stack>
  )
}
