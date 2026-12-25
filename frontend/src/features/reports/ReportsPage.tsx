import { useState } from 'react'
import {
  Alert,
  Button,
  FormField,
  Grid,
  Inline,
  Input,
  PageHeader,
  PageSection,
  Select,
  Spinner,
  Stack,
  Toolbar,
} from '@syftnex/ui'
import { Download } from 'lucide-react'
import {
  api,
  apiDownload,
  currentMonth,
  errorMessage,
  monthLabel,
} from '../../services/api'
import type { EmployeeList } from '../../services/api'
import { EmployeeCombobox, useLoad } from '../../shared/ui'

const REPORTS = [
  {
    id: 'employee-register',
    title: 'Employee register',
    description:
      'Employee records with code, department, designation, joining date and status.',
  },
  {
    id: 'attendance-summary',
    title: 'Monthly attendance summary',
    description:
      'Present, absent, half-day, leave and holiday counts per employee for the selected month.',
  },
  {
    id: 'leave-summary',
    title: 'Leave summary',
    description: 'Approved leave days per employee and leave category.',
  },
  {
    id: 'payroll-register',
    title: 'Monthly payroll register',
    description:
      'Gross earnings, deductions and net payable per employee for the selected month.',
  },
] as const

export function ReportsPage() {
  const [month, setMonth] = useState(currentMonth())
  const [employeeId, setEmployeeId] = useState('')
  const [status, setStatus] = useState('')
  const [busyId, setBusyId] = useState<string | null>(null)
  const [error, setError] = useState<unknown>(null)

  const employees = useLoad<EmployeeList>(
    () => api('/employees?status=all'),
    [],
  )

  async function download(reportId: string, format: 'csv' | 'pdf') {
    // Send only filters the report actually applies; the backend
    // rejects invalid filter values instead of ignoring them.
    const statusesByReport: Record<string, string[]> = {
      'employee-register': ['active', 'archived'],
      'attendance-summary': [],
      'leave-summary': ['pending', 'approved', 'rejected'],
      'payroll-register': ['draft', 'finalized'],
    }
    const params = new URLSearchParams()
    if (month && reportId !== 'employee-register') params.set('month', month)
    if (employeeId) params.set('employee_id', employeeId)
    if (status && (statusesByReport[reportId] ?? []).includes(status)) {
      params.set('status', status)
    }
    const query = params.toString()
    setBusyId(`${reportId}.${format}`)
    setError(null)
    try {
      const title =
        REPORTS.find((report) => report.id === reportId)?.title ?? reportId
      await apiDownload(
        `/reports/${reportId}.${format}${query ? `?${query}` : ''}`,
        `${reportId}-${month || 'all'}.${format}`,
        'GET',
        undefined,
        `${title} (${format.toUpperCase()}) downloaded.`,
      )
    } catch (caught) {
      setError(caught)
    } finally {
      setBusyId(null)
    }
  }

  const shownError = error ?? employees.error

  return (
    <Stack>
      <PageHeader
        title="Reports"
        description="Exports reflect the filters below and are generated locally on this computer."
      />
      {shownError ? (
        <Alert tone="error" role="alert">
          {errorMessage(shownError)}
        </Alert>
      ) : null}

      <PageSection
        title="Filters"
        description={
          month
            ? `Month filter: ${monthLabel(month)}, applying to the attendance, leave and payroll reports. The employee register ignores the month. Leave employee and status empty to include everything.`
            : 'No month filter. Leave employee and status empty to include everything.'
        }
        actions={
          <Button
            type="button"
            variant="quiet"
            disabled={month === currentMonth() && !employeeId && !status}
            onClick={() => {
              setMonth(currentMonth())
              setEmployeeId('')
              setStatus('')
            }}
          >
            Reset filters
          </Button>
        }
      >
        <Toolbar aria-label="Report filters">
          <FormField label="Month">
            <Input
              type="month"
              value={month}
              onChange={(event) => setMonth(event.target.value)}
            />
          </FormField>
          <EmployeeCombobox
            employees={employees.data?.items ?? []}
            value={employeeId}
            onChange={setEmployeeId}
            clearable
            placeholder="All employees"
            loading={employees.loading && !employees.data}
            disabled={employees.loading && !employees.data}
          />
          <FormField label="Status">
            <Select
              value={status}
              onChange={(event) => setStatus(event.target.value)}
            >
              <option value="">Any status</option>
              <option value="active">Active</option>
              <option value="archived">Archived</option>
              <option value="pending">Pending</option>
              <option value="approved">Approved</option>
              <option value="rejected">Rejected</option>
              <option value="draft">Draft</option>
              <option value="finalized">Finalized</option>
            </Select>
          </FormField>
          {employees.loading && !employees.data ? (
            <Inline role="status">
              <Spinner aria-label="Loading employees" /> Loading employees…
            </Inline>
          ) : null}
        </Toolbar>
      </PageSection>

      <Grid>
        {REPORTS.map((report) => (
          <PageSection
            key={report.id}
            title={report.title}
            description={report.description}
          >
            <Inline>
              <Button
                type="button"
                variant="secondary"
                leadingIcon={<Download size={16} aria-hidden="true" />}
                aria-label={`Download ${report.title} as CSV`}
                loading={busyId === `${report.id}.csv`}
                onClick={() => void download(report.id, 'csv')}
              >
                Download CSV
              </Button>
              <Button
                type="button"
                variant="secondary"
                leadingIcon={<Download size={16} aria-hidden="true" />}
                aria-label={`Download ${report.title} as PDF`}
                loading={busyId === `${report.id}.pdf`}
                onClick={() => void download(report.id, 'pdf')}
              >
                Download PDF
              </Button>
            </Inline>
          </PageSection>
        ))}
      </Grid>
    </Stack>
  )
}
