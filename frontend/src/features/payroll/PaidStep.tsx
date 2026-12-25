import {
  Alert,
  Button,
  DashboardGrid,
  DatePicker,
  FormField,
  Grid,
  Inline,
  Input,
  KpiCard,
  PageSection,
  Stack,
  StatusBadge,
  SummaryTable,
} from '@syftnex/ui'
import { monthLabel } from '../../services/api'
import type { PayrollProcessState } from './usePayrollProcess'

export function PaidStep({ ctx }: { ctx: PayrollProcessState }) {
  const {
    canRecordPayment,
    run,
    busy,
    paidDate,
    setPaidDate,
    paymentReference,
    setPaymentReference,
    isFinalized,
    money,
    unpaidLines,
    runInline,
    markPayment,
    markAllPaid,
  } = ctx
  if (!run) return null
  return (
    <PageSection
      title="Record payment"
      description="Mark each line paid once payment has actually been made. Marking paid records it here; it does not initiate a bank transfer."
    >
      <Stack>
        <DashboardGrid columns={3}>
          <KpiCard
            label="Paid"
            value={`${run.lines.length - unpaidLines.length} of ${run.lines.length}`}
          />
          <KpiCard label="Unpaid" value={String(unpaidLines.length)} />
          <KpiCard label="Net payable" value={money(run.totals.net_minor)} />
        </DashboardGrid>
        {canRecordPayment && isFinalized ? (
          <Stack>
            <Grid>
              <DatePicker
                label="Payment date"
                value={paidDate || null}
                onValueChange={(value) => setPaidDate(value ?? '')}
              />
              <FormField label="Payment reference (optional)">
                <Input
                  value={paymentReference}
                  placeholder="e.g. bank transfer reference"
                  onChange={(event) => setPaymentReference(event.target.value)}
                />
              </FormField>
            </Grid>
            <Inline>
              <Button
                type="button"
                variant="secondary"
                loading={busy}
                disabled={unpaidLines.length === 0}
                onClick={() => void runInline(markAllPaid)}
              >
                Mark all unpaid as paid
              </Button>
            </Inline>
          </Stack>
        ) : (
          <Alert tone="info" role="status">
            {isFinalized
              ? 'An administrator records payments. This view is read-only for operators.'
              : 'Finalize the run before recording payment.'}
          </Alert>
        )}
        <SummaryTable>
          <caption>Payment status for {monthLabel(run.month)}</caption>
          <thead>
            <tr>
              <th scope="col">Employee</th>
              <th scope="col">Net</th>
              <th scope="col">Status</th>
              <th scope="col">Paid date</th>
              <th scope="col">Reference</th>
              <th scope="col">Action</th>
            </tr>
          </thead>
          <tbody>
            {run.lines.map((line) => (
              <tr key={line.id}>
                <th scope="row">{line.employee_name}</th>
                <td>{money(line.net_minor)}</td>
                <td>
                  <StatusBadge
                    tone={line.paid_status === 'paid' ? 'success' : 'neutral'}
                  >
                    {line.paid_status}
                  </StatusBadge>
                </td>
                <td>{line.paid_date ?? '—'}</td>
                <td>{line.payment_reference ?? '—'}</td>
                <td>
                  {canRecordPayment && isFinalized ? (
                    line.paid_status === 'paid' ? (
                      <Button
                        type="button"
                        variant="quiet"
                        aria-label={`Mark ${line.employee_name} unpaid`}
                        loading={busy}
                        onClick={() =>
                          void runInline(() => markPayment(line, 'unpaid'))
                        }
                      >
                        Mark unpaid
                      </Button>
                    ) : (
                      <Button
                        type="button"
                        variant="quiet"
                        aria-label={`Mark ${line.employee_name} paid`}
                        loading={busy}
                        onClick={() =>
                          void runInline(() => markPayment(line, 'paid'))
                        }
                      >
                        Mark paid
                      </Button>
                    )
                  ) : (
                    '—'
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </SummaryTable>
        {unpaidLines.length === 0 && run.lines.length > 0 ? (
          <Alert tone="success" role="status">
            Every line is marked paid. Finish to return to the payroll list.
          </Alert>
        ) : null}
      </Stack>
    </PageSection>
  )
}
