import { useState } from 'react'
import { tableCsvExport } from '../../shared/tableExport'
import {
  Alert,
  Button,
  DataTable,
  DatePicker,
  FormField,
  Inline,
  Input,
  PageHeader,
  PageSection,
  Select,
  Stack,
  StatusBadge,
  Toolbar,
  toast,
} from '@syftnex/ui'
import {
  api,
  currentMonth,
  errorMessage,
  monthLabel,
  todayIso,
} from '../../services/api'
import type {
  AttendanceAuditItem,
  AttendanceDayItem,
  AttendanceMonthlyItem,
  AttendanceStatus,
} from '../../services/api'
import { useLoad } from '../../shared/ui'

const STATUSES: { value: AttendanceStatus; label: string }[] = [
  { value: 'present', label: 'Present' },
  { value: 'absent', label: 'Absent' },
  { value: 'half_day', label: 'Half day' },
  { value: 'leave', label: 'Leave' },
  { value: 'holiday', label: 'Holiday' },
]

interface DraftEntry {
  status: AttendanceStatus | ''
  note: string
  reason: string
  original: AttendanceStatus | null
}

export function AttendancePage() {
  const [date, setDate] = useState(todayIso())
  const [month, setMonth] = useState(currentMonth())
  const [drafts, setDrafts] = useState<Record<number, DraftEntry>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [auditFor, setAuditFor] = useState<{ id: number; name: string } | null>(
    null,
  )

  const day = useLoad<{ date: string; items: AttendanceDayItem[] }>(
    () => api(`/attendance?date=${date}`),
    [date],
  )
  const monthly = useLoad<{ month: string; items: AttendanceMonthlyItem[] }>(
    () => api(`/attendance/monthly?month=${month}`),
    [month],
  )
  const audit = useLoad<{ items: AttendanceAuditItem[] }>(
    () =>
      auditFor
        ? api(`/attendance/audit?employee_id=${auditFor.id}`)
        : Promise.resolve({ items: [] }),
    [auditFor?.id],
  )

  // Reset the editable drafts whenever a new day loads (adjusting
  // state during render, per React docs, instead of in an effect).
  const [draftsFor, setDraftsFor] = useState(day.data)
  if (day.data !== draftsFor) {
    setDraftsFor(day.data)
    if (day.data) {
      const next: Record<number, DraftEntry> = {}
      for (const item of day.data.items) {
        next[item.employee_id] = {
          status: item.status ?? '',
          note: item.note ?? '',
          reason: '',
          original: item.status,
        }
      }
      setDrafts(next)
    }
  }

  function updateDraft(employeeId: number, patch: Partial<DraftEntry>) {
    setDrafts((current) => {
      const existing = current[employeeId]
      if (!existing) return current
      return { ...current, [employeeId]: { ...existing, ...patch } }
    })
  }

  function markAllPresent() {
    setDrafts((current) => {
      const next: Record<number, DraftEntry> = {}
      for (const [id, entry] of Object.entries(current)) {
        next[Number(id)] = { ...entry, status: 'present' }
      }
      return next
    })
  }

  async function handleSave() {
    const missingReason = Object.values(drafts).some(
      (entry) =>
        entry.original !== null &&
        entry.status !== '' &&
        entry.status !== entry.original &&
        !entry.reason.trim(),
    )
    if (missingReason) {
      setError(
        new Error(
          'Enter a correction reason for each changed attendance status.',
        ),
      )
      return
    }
    const entries = Object.entries(drafts)
      .filter(([, entry]) => entry.status !== '')
      .map(([id, entry]) => ({
        employee_id: Number(id),
        status: entry.status,
        note: entry.note.trim() ? entry.note.trim() : null,
        ...(entry.original !== null && entry.original !== entry.status
          ? { reason: entry.reason.trim() }
          : {}),
      }))
    if (entries.length === 0) {
      setError(new Error('Mark at least one employee before saving.'))
      return
    }
    setBusy(true)
    setError(null)
    try {
      await api('/attendance/bulk', {
        method: 'POST',
        body: { date, entries },
      })
      toast.success(
        `Attendance saved for ${date} (${entries.length} employee(s)).`,
      )
      day.reload()
      monthly.reload()
    } catch (caught) {
      setError(caught)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Stack>
      <PageHeader
        title="Attendance"
        description="Mark daily attendance for active employees. Corrections keep an audit entry."
      />
      {error ? (
        <Alert tone="error" role="alert">
          {errorMessage(error)}
        </Alert>
      ) : null}

      <PageSection
        title="Daily marking"
        actions={
          <Inline>
            <Button type="button" variant="secondary" onClick={markAllPresent}>
              Mark all present
            </Button>
            <Button
              type="button"
              variant="primary"
              loading={busy}
              onClick={() => void handleSave()}
            >
              Save attendance
            </Button>
          </Inline>
        }
      >
        <Stack>
          <Toolbar aria-label="Daily attendance date">
            <DatePicker
              label="Date"
              required
              clearable={false}
              value={date}
              onValueChange={(value) => {
                if (value) setDate(value)
              }}
            />
          </Toolbar>
          {day.error && day.data ? (
            <Alert tone="error" role="alert">
              {errorMessage(day.error)}
            </Alert>
          ) : null}
          <DataTable
            variant="listing"
            label="Daily attendance"
            onExport={tableCsvExport('daily-attendance.csv')}
            data={day.data?.items ?? []}
            getRowId={(item) => String(item.employee_id)}
            loading={day.loading && !day.data}
            error={day.error && !day.data ? errorMessage(day.error) : undefined}
            emptyContent="No active employees to mark. Add employees first."
            enableRowSelection={false}
            defaultPagination={{ pageIndex: 0, pageSize: 25 }}
            pageSizeOptions={[10, 25, 50]}
            columns={[
              {
                id: 'code',
                header: 'Code',
                headerLabel: 'Code',
                accessor: (item) => item.code,
                filter: { type: 'text' },
              },
              {
                id: 'employee',
                header: 'Employee',
                headerLabel: 'Employee',
                accessor: (item) => item.employee_name,
                filter: { type: 'text' },
              },
              {
                id: 'status',
                header: 'Status',
                headerLabel: 'Status',
                accessor: (item) => drafts[item.employee_id]?.status ?? '',
                filter: {
                  type: 'multi',
                  options: [{ value: '', label: 'Not marked' }, ...STATUSES],
                },
                enableSorting: false,
                enableGlobalFilter: false,
                cell: ({ row: item }) => (
                  <Select
                    aria-label={`Status for ${item.employee_name}`}
                    value={drafts[item.employee_id]?.status ?? ''}
                    onChange={(event) => {
                      const value = event.target.value
                      const match = STATUSES.find(
                        (status) => status.value === value,
                      )
                      if (value === '' || match) {
                        updateDraft(item.employee_id, {
                          status: match ? match.value : '',
                        })
                      }
                    }}
                  >
                    <option value="">Not marked</option>
                    {STATUSES.map((status) => (
                      <option key={status.value} value={status.value}>
                        {status.label}
                      </option>
                    ))}
                  </Select>
                ),
              },
              {
                id: 'note',
                header: 'Note',
                headerLabel: 'Note',
                accessor: (item) => drafts[item.employee_id]?.note ?? '',
                enableSorting: false,
                enableGlobalFilter: false,
                cell: ({ row: item }) => (
                  <Input
                    aria-label={`Note for ${item.employee_name}`}
                    value={drafts[item.employee_id]?.note ?? ''}
                    onChange={(event) =>
                      updateDraft(item.employee_id, {
                        note: event.target.value,
                      })
                    }
                  />
                ),
              },
              {
                id: 'correction',
                header: 'Correction reason',
                headerLabel: 'Correction reason',
                accessor: (item) => drafts[item.employee_id]?.original ?? '',
                enableSorting: false,
                enableGlobalFilter: false,
                cell: ({ row: item }) => {
                  const draft = drafts[item.employee_id]
                  const changed =
                    draft !== undefined &&
                    draft.original !== null &&
                    draft.status !== '' &&
                    draft.status !== draft.original
                  return changed ? (
                    <Input
                      aria-label={`Correction reason for ${item.employee_name}`}
                      placeholder="Why is this changing?"
                      value={draft.reason}
                      onChange={(event) =>
                        updateDraft(item.employee_id, {
                          reason: event.target.value,
                        })
                      }
                    />
                  ) : (
                    <span>{draft?.original ? 'Saved' : '—'}</span>
                  )
                },
              },
            ]}
          />
          <p>
            <small>
              Weekly holidays come from the working days in Settings; public and
              company holidays are managed in Settings → Holidays.
            </small>
          </p>
        </Stack>
      </PageSection>

      <PageSection title={`Monthly summary — ${monthLabel(month)}`}>
        <Stack>
          <Toolbar aria-label="Monthly summary month">
            <FormField label="Month">
              <Input
                type="month"
                value={month}
                onChange={(event) => {
                  if (event.target.value) setMonth(event.target.value)
                }}
              />
            </FormField>
          </Toolbar>
          {monthly.error && monthly.data ? (
            <Alert tone="error" role="alert">
              {errorMessage(monthly.error)}
            </Alert>
          ) : null}
          <DataTable
            variant="listing"
            label="Monthly attendance summary"
            onExport={tableCsvExport('monthly-attendance.csv')}
            data={monthly.data?.items ?? []}
            getRowId={(item) => String(item.employee_id)}
            loading={monthly.loading && !monthly.data}
            error={
              monthly.error && !monthly.data
                ? errorMessage(monthly.error)
                : undefined
            }
            emptyContent={`No attendance recorded for ${monthLabel(month)} yet.`}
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
                id: 'present',
                header: 'Present',
                headerLabel: 'Present',
                align: 'end',
                accessor: (item) => item.present,
                filter: { type: 'number' },
              },
              {
                id: 'absent',
                header: 'Absent',
                headerLabel: 'Absent',
                align: 'end',
                accessor: (item) => item.absent,
                filter: { type: 'number' },
              },
              {
                id: 'half_day',
                header: 'Half day',
                headerLabel: 'Half day',
                align: 'end',
                accessor: (item) => item.half_day,
                filter: { type: 'number' },
              },
              {
                id: 'leave',
                header: 'Leave',
                headerLabel: 'Leave',
                align: 'end',
                accessor: (item) => item.leave,
                filter: { type: 'number' },
              },
              {
                id: 'holiday',
                header: 'Holiday',
                headerLabel: 'Holiday',
                align: 'end',
                accessor: (item) => item.holiday,
                filter: { type: 'number' },
              },
            ]}
            renderRowActions={(item) => (
              <Button
                type="button"
                variant="quiet"
                aria-label={`Attendance corrections for ${item.employee_name}`}
                onClick={() =>
                  setAuditFor({
                    id: item.employee_id,
                    name: item.employee_name,
                  })
                }
              >
                Corrections
              </Button>
            )}
          />
        </Stack>
      </PageSection>

      {auditFor ? (
        <PageSection
          title={`Attendance corrections — ${auditFor.name}`}
          actions={
            <Button
              type="button"
              variant="quiet"
              onClick={() => setAuditFor(null)}
            >
              Close
            </Button>
          }
        >
          <Stack>
            {audit.error && audit.data ? (
              <Alert tone="error" role="alert">
                {errorMessage(audit.error)}
              </Alert>
            ) : null}
            <DataTable
              variant="listing"
              label="Attendance corrections"
              onExport={tableCsvExport('attendance-corrections.csv')}
              data={audit.data?.items ?? []}
              getRowId={(item) => String(item.id)}
              loading={audit.loading}
              error={
                audit.error && !audit.data
                  ? errorMessage(audit.error)
                  : undefined
              }
              emptyContent="No corrections recorded for this employee."
              enableRowSelection={false}
              defaultPagination={{ pageIndex: 0, pageSize: 25 }}
              pageSizeOptions={[10, 25, 50]}
              columns={[
                {
                  id: 'date',
                  header: 'Date',
                  headerLabel: 'Date',
                  accessor: (item) => item.date,
                  filter: { type: 'date' },
                },
                {
                  id: 'from',
                  header: 'From',
                  headerLabel: 'From',
                  accessor: (item) => item.old_status ?? '',
                  filter: { type: 'multi', options: STATUSES },
                  cell: ({ row: item }) => (
                    <StatusBadge tone="neutral">
                      {item.old_status ?? '—'}
                    </StatusBadge>
                  ),
                },
                {
                  id: 'to',
                  header: 'To',
                  headerLabel: 'To',
                  accessor: (item) => item.new_status ?? '',
                  filter: { type: 'multi', options: STATUSES },
                  cell: ({ row: item }) => (
                    <StatusBadge tone="info">
                      {item.new_status ?? '—'}
                    </StatusBadge>
                  ),
                },
                {
                  id: 'reason',
                  header: 'Reason',
                  headerLabel: 'Reason',
                  accessor: (item) => item.reason ?? '',
                  filter: { type: 'text' },
                  cell: ({ row: item }) => item.reason ?? '—',
                },
                {
                  id: 'by',
                  header: 'By',
                  headerLabel: 'By',
                  accessor: (item) => item.actor,
                  filter: { type: 'text' },
                },
                {
                  id: 'recorded',
                  header: 'Recorded',
                  headerLabel: 'Recorded',
                  accessor: (item) => item.created_at,
                },
              ]}
            />
          </Stack>
        </PageSection>
      ) : null}
    </Stack>
  )
}
