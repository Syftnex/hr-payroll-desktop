import {
  Button,
  DashboardGrid,
  EmptyState,
  ErrorState,
  FormField,
  Grid,
  Inline,
  Input,
  KpiCard,
  PageSection,
  Spinner,
  Stack,
  SummaryTable,
} from '@syftnex/ui'
import { errorMessage, monthLabel } from '../../services/api'
import type { PayrollProcessState } from './usePayrollProcess'
import { PayrollWarnings } from './payrollSteps'

export function AttendanceStep({ ctx }: { ctx: PayrollProcessState }) {
  const { run, month, setMonth, attendanceMonth, attendance, isDraft } = ctx
  return (
    <PageSection
      title="Review attendance"
      description={`Recorded absences and approved unpaid leave for ${monthLabel(attendanceMonth)} feed the draft calculation.`}
    >
      <Stack>
        {!run ? (
          <Grid>
            <FormField
              label="Payroll month"
              description="The draft includes active employees with salary structures for this month."
            >
              <Input
                required
                type="month"
                value={month}
                onChange={(event) => setMonth(event.target.value)}
              />
            </FormField>
          </Grid>
        ) : null}
        <PayrollWarnings run={run} />
        {attendance.loading && !attendance.data ? (
          <Inline role="status">
            <Spinner aria-label="Loading attendance summary" /> Loading
            attendance summary…
          </Inline>
        ) : attendance.error && !attendance.data ? (
          <Stack>
            <ErrorState>{errorMessage(attendance.error)}</ErrorState>
            <Inline>
              <Button
                type="button"
                variant="secondary"
                onClick={attendance.reload}
              >
                Retry attendance
              </Button>
            </Inline>
          </Stack>
        ) : (attendance.data?.items.length ?? 0) === 0 ? (
          <EmptyState>
            No attendance recorded for {monthLabel(attendanceMonth)} yet. Record
            attendance first, or continue — warnings will flag unresolved inputs
            before you finalize.
          </EmptyState>
        ) : (
          <Stack>
            <DashboardGrid columns={3}>
              <KpiCard
                label="Employees"
                value={String(attendance.data?.items.length ?? 0)}
              />
              <KpiCard
                label="Absent days"
                value={String(
                  (attendance.data?.items ?? []).reduce(
                    (sum, item) => sum + item.absent,
                    0,
                  ),
                )}
              />
              <KpiCard
                label="Leave days"
                value={String(
                  (attendance.data?.items ?? []).reduce(
                    (sum, item) => sum + item.leave,
                    0,
                  ),
                )}
              />
            </DashboardGrid>
            <SummaryTable>
              <caption>
                Attendance summary for {monthLabel(attendanceMonth)}
              </caption>
              <thead>
                <tr>
                  <th scope="col">Employee</th>
                  <th scope="col">Present</th>
                  <th scope="col">Absent</th>
                  <th scope="col">Half days</th>
                  <th scope="col">Leave</th>
                  <th scope="col">Holidays</th>
                </tr>
              </thead>
              <tbody>
                {(attendance.data?.items ?? []).map((item) => (
                  <tr key={item.employee_id}>
                    <th scope="row">{item.employee_name}</th>
                    <td>{item.present}</td>
                    <td>{item.absent}</td>
                    <td>{item.half_day}</td>
                    <td>{item.leave}</td>
                    <td>{item.holiday}</td>
                  </tr>
                ))}
              </tbody>
            </SummaryTable>
          </Stack>
        )}
        {isDraft ? (
          <p>
            <small>
              If attendance changed after this draft was created, use Recompute
              in the Inputs step so the preview picks it up.
            </small>
          </p>
        ) : null}
      </Stack>
    </PageSection>
  )
}
