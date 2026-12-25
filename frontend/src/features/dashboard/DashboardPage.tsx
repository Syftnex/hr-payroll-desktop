import {
  Alert,
  Button,
  DashboardGrid,
  DashboardWidget,
  Inline,
  KpiCard,
  Progress,
  QuickActions,
  Stack,
  SummaryTable,
} from '@syftnex/ui'
import {
  ArrowRight,
  Calendar,
  Clock,
  RefreshCw,
  UserCheck,
  Users,
} from 'lucide-react'
import { api, formatMoney, monthLabel } from '../../services/api'
import type { Company, DashboardData, EmployeeList } from '../../services/api'
import {
  Empty,
  ErrorAlert,
  ErrorBlock,
  PageHead,
  PageSkeleton,
  StatusBadge,
  useLoad,
} from '../../shared/ui'

export type View =
  | 'dashboard'
  | 'employees'
  | 'attendance'
  | 'leave'
  | 'payroll'
  | 'reports'
  | 'roles'
  | 'audit-log'
  | 'settings'

export function DashboardPage({
  company,
  isAdmin = false,
  onNavigate,
}: {
  company: Company
  isAdmin?: boolean
  onNavigate: (view: View) => void
}) {
  const { data, error, loading, reload } = useLoad<DashboardData>(
    () => api<DashboardData>('/dashboard'),
    [],
  )
  const employees = useLoad<EmployeeList>(
    () => api<EmployeeList>('/employees?search=&status=active'),
    [],
  )

  const refresh = () => {
    reload()
    employees.reload()
  }

  return (
    <Stack>
      <PageHead
        title="Overview"
        description={`${company.name} · ${company.currency} · ${company.timezone} · offline, this computer only`}
        actions={
          <Inline>
            <Button
              type="button"
              variant="secondary"
              leadingIcon={<RefreshCw size={16} aria-hidden="true" />}
              onClick={refresh}
            >
              Refresh
            </Button>
            <Button
              type="button"
              variant="primary"
              trailingIcon={<ArrowRight size={16} aria-hidden="true" />}
              onClick={() => onNavigate('reports')}
            >
              Reports
            </Button>
          </Inline>
        }
      />
      {error && !data ? (
        <ErrorBlock error={error} onRetry={reload} />
      ) : (
        <ErrorAlert error={error} />
      )}
      {loading && !data ? <PageSkeleton label="Loading dashboard…" /> : null}
      {data?.backup_due ? (
        <Alert tone="warning" role="status">
          <Inline>
            <span>
              <strong>Backup due.</strong>{' '}
              {data.last_backup_at
                ? `Last backup ${new Date(data.last_backup_at).toLocaleString()}${data.days_since_backup !== null && data.days_since_backup !== undefined ? ` (${data.days_since_backup} day(s) ago)` : ''}; backups are due every ${data.due_after_days ?? 7} day(s).`
                : 'No backup has been recorded yet.'}{' '}
              {data.destination_configured
                ? 'A destination folder is configured for scheduled copies.'
                : 'No external destination folder is configured yet.'}{' '}
              {isAdmin
                ? 'Download a backup or run the scheduled backup from Settings.'
                : 'Ask an administrator to download a backup — operators can view backup status in Settings.'}
            </span>
            <Button
              type="button"
              variant="secondary"
              onClick={() => onNavigate('settings')}
            >
              {isAdmin ? 'Open backup settings' : 'View backup status'}
            </Button>
          </Inline>
        </Alert>
      ) : null}
      {data ? (
        <>
          <DashboardGrid columns={4} joined>
            <KpiCard
              label="Active employees"
              value={data.active_employees}
              icon={<Users size={16} aria-hidden="true" />}
              detail={
                <Stack>
                  <span>of {data.employee_limit} included in this edition</span>
                  <Progress
                    value={data.active_employees}
                    max={data.employee_limit}
                    aria-label={`${data.active_employees} of ${data.employee_limit} active employees used`}
                  />
                </Stack>
              }
              iconTone="primary"
            />
            <KpiCard
              label="Present today"
              value={data.present_today}
              icon={<UserCheck size={16} aria-hidden="true" />}
              detail="marked present for today"
              iconTone="success"
            />
            <KpiCard
              label="On leave today"
              value={data.on_leave_today}
              icon={<Calendar size={16} aria-hidden="true" />}
              detail="approved leave covering today"
              iconTone="info"
            />
            <KpiCard
              label="Pending leave"
              value={data.pending_leave}
              icon={<Clock size={16} aria-hidden="true" />}
              detail="requests waiting for a decision"
              iconTone="warning"
            />
          </DashboardGrid>

          <DashboardGrid columns="2:1">
            <DashboardWidget
              title="Latest payroll summary"
              {...(data.latest_payroll
                ? {
                    description: `Latest payroll run, ${monthLabel(data.latest_payroll.month)}`,
                  }
                : {})}
              actions={
                <Button
                  type="button"
                  variant="quiet"
                  trailingIcon={<ArrowRight size={16} aria-hidden="true" />}
                  onClick={() => onNavigate('payroll')}
                >
                  Open payroll
                </Button>
              }
            >
              {data.latest_payroll ? (
                <SummaryTable
                  aria-label={`Latest payroll run, ${monthLabel(data.latest_payroll.month)}`}
                >
                  <tbody>
                    <tr>
                      <th scope="row">Period</th>
                      <td>{monthLabel(data.latest_payroll.month)}</td>
                    </tr>
                    <tr>
                      <th scope="row">Status</th>
                      <td>
                        <StatusBadge status={data.latest_payroll.status} />
                      </td>
                    </tr>
                    <tr>
                      <th scope="row">Net payable</th>
                      <td>
                        {data.latest_payroll.net_minor === null
                          ? '—'
                          : formatMoney(
                              data.latest_payroll.net_minor,
                              data.latest_payroll.currency ?? company.currency,
                            )}
                      </td>
                    </tr>
                    <tr>
                      <th scope="row">Active employees</th>
                      <td>{data.active_employees}</td>
                    </tr>
                    <tr>
                      <th scope="row">Present today</th>
                      <td>{data.present_today}</td>
                    </tr>
                    <tr>
                      <th scope="row">On leave today</th>
                      <td>{data.on_leave_today}</td>
                    </tr>
                  </tbody>
                </SummaryTable>
              ) : (
                <Empty
                  action={
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => onNavigate('employees')}
                    >
                      Add employees
                    </Button>
                  }
                >
                  No payroll run yet. Add employees with salary structures, mark
                  attendance, then create the first monthly run.
                </Empty>
              )}
            </DashboardWidget>

            <DashboardWidget title="Quick actions">
              <QuickActions label="Quick actions">
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => onNavigate('employees')}
                >
                  Employees
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => onNavigate('attendance')}
                >
                  Mark attendance
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => onNavigate('leave')}
                >
                  Review leave
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => onNavigate('reports')}
                >
                  Reports
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => onNavigate('settings')}
                >
                  Backup &amp; settings
                </Button>
              </QuickActions>
            </DashboardWidget>
          </DashboardGrid>

          <DashboardWidget
            span="full"
            title="Employees"
            {...(employees.data && employees.data.items.length > 0
              ? {
                  description: `Active employees, showing ${Math.min(5, employees.data.items.length)} of ${employees.data.active_count}`,
                }
              : {})}
            actions={
              <Button
                type="button"
                variant="quiet"
                trailingIcon={<ArrowRight size={16} aria-hidden="true" />}
                onClick={() => onNavigate('employees')}
              >
                View all employees
              </Button>
            }
          >
            {employees.error && !employees.data ? (
              <ErrorBlock error={employees.error} onRetry={employees.reload} />
            ) : employees.loading && !employees.data ? (
              <PageSkeleton label="Loading employees…" />
            ) : employees.data && employees.data.items.length > 0 ? (
              <SummaryTable
                aria-label={`Active employees, showing ${Math.min(5, employees.data.items.length)} of ${employees.data.active_count}`}
              >
                <thead>
                  <tr>
                    <th scope="col">Code</th>
                    <th scope="col">Name</th>
                    <th scope="col">Department</th>
                    <th scope="col">Designation</th>
                    <th scope="col">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {employees.data.items.slice(0, 5).map((employee) => (
                    <tr key={employee.id}>
                      <td>{employee.code}</td>
                      <th scope="row">{employee.name}</th>
                      <td>{employee.department ?? '—'}</td>
                      <td>{employee.designation ?? '—'}</td>
                      <td>
                        <StatusBadge status={employee.status} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </SummaryTable>
            ) : (
              <Empty
                action={
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => onNavigate('employees')}
                  >
                    Add employees
                  </Button>
                }
              >
                No active employees yet.
              </Empty>
            )}
          </DashboardWidget>
        </>
      ) : null}
    </Stack>
  )
}
