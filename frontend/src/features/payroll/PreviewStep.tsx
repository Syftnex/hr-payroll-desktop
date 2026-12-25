import {
  Avatar,
  Button,
  Checkbox,
  DashboardGrid,
  DataTable,
  EmptyState,
  FormField,
  Grid,
  Inline,
  Input,
  KpiCard,
  Label,
  PageSection,
  Select,
  Stack,
  StatusBadge,
  SummaryTable,
} from '@syftnex/ui'
import { tableCsvExport } from '../../shared/tableExport'
import { monthLabel } from '../../services/api'
import type { PayrollProcessState } from './usePayrollProcess'
import { STEP_INPUTS, PayrollWarnings } from './payrollSteps'

export function PreviewStep({ ctx }: { ctx: PayrollProcessState }) {
  const {
    company,
    canAdjust,
    run,
    busy,
    warningsAck,
    setWarningsAck,
    setOneTimeLineId,
    adjustmentLineId,
    setAdjustmentLineId,
    adjustmentDescription,
    setAdjustmentDescription,
    adjustmentAmount,
    setAdjustmentAmount,
    isDraft,
    isFinalized,
    money,
    adjustmentsByLine,
    goToStep,
    addAdjustment,
    runInline,
    downloadPayslip,
  } = ctx
  if (!run) return null
  return (
    <Stack>
      <PayrollWarnings run={run} />
      {isDraft && run.warnings.length > 0 ? (
        <Inline>
          <Checkbox
            id="payroll-warnings-ack"
            checked={warningsAck}
            onChange={(event) => setWarningsAck(event.target.checked)}
          />
          <Label htmlFor="payroll-warnings-ack">
            I have reviewed these warnings and want to continue to finalizing.
          </Label>
        </Inline>
      ) : null}
      <DashboardGrid columns={3}>
        <KpiCard label="Gross earnings" value={money(run.totals.gross_minor)} />
        <KpiCard
          label="Total deductions"
          value={money(run.totals.deductions_minor)}
        />
        <KpiCard
          label="Net payable"
          value={money(run.totals.net_minor)}
          detail={
            <Inline>
              <span>{run.lines.length} employee(s)</span>
              <StatusBadge tone={isDraft ? 'warning' : 'success'}>
                {run.status}
              </StatusBadge>
            </Inline>
          }
        />
      </DashboardGrid>

      <DataTable
        variant="listing"
        label={`Payroll lines for ${monthLabel(run.month)}`}
        onExport={tableCsvExport('payroll-lines.csv')}
        data={run.lines}
        getRowId={(line) => String(line.id)}
        emptyContent={
          <EmptyState>
            No employees in this run. Check active employees have salary
            structures, then recompute from Inputs.
          </EmptyState>
        }
        defaultPagination={{ pageIndex: 0, pageSize: 25 }}
        pageSizeOptions={[10, 25, 50]}
        columns={[
          {
            id: 'employee',
            size: 150,
            header: 'Employee',
            headerLabel: 'Employee',
            accessor: (line) => `${line.employee_name} ${line.code}`,
            filter: { type: 'text' },
            cell: ({ row: line }) => (
              <Inline>
                <Avatar name={line.employee_name} />
                <Stack>
                  <span>{line.employee_name}</span>
                  <small>{line.code}</small>
                </Stack>
              </Inline>
            ),
          },
          {
            id: 'basic',
            size: 120,
            header: 'Basic',
            headerLabel: 'Basic',
            align: 'end',
            accessor: (line) => line.basic_minor,
            cell: ({ row: line }) => money(line.basic_minor),
          },
          {
            id: 'gross',
            size: 120,
            header: 'Gross',
            headerLabel: 'Gross',
            align: 'end',
            accessor: (line) => line.gross_minor,
            cell: ({ row: line }) => money(line.gross_minor),
          },
          {
            id: 'deductions',
            size: 135,
            header: 'Deductions',
            headerLabel: 'Deductions',
            align: 'end',
            accessor: (line) => line.deductions_minor,
            cell: ({ row: line }) => money(line.deductions_minor),
          },
          {
            id: 'unpaid-days',
            size: 100,
            header: 'Unpaid',
            headerLabel: 'Unpaid days',
            align: 'end',
            accessor: (line) => line.unpaid_days,
            filter: { type: 'number' },
            cell: ({ row: line }) => line.unpaid_days,
          },
          {
            id: 'net',
            size: 125,
            header: 'Net',
            headerLabel: 'Net',
            align: 'end',
            accessor: (line) => line.net_minor,
            cell: ({ row: line }) => <strong>{money(line.net_minor)}</strong>,
          },
          {
            id: 'payment',
            size: 120,
            header: 'Payment',
            headerLabel: 'Payment',
            accessor: (line) => line.paid_status,
            filter: {
              type: 'multi',
              options: [
                { value: 'paid', label: 'paid' },
                { value: 'unpaid', label: 'unpaid' },
              ],
            },
            cell: ({ row: line }) => (
              <Stack>
                <StatusBadge
                  tone={line.paid_status === 'paid' ? 'success' : 'neutral'}
                >
                  {line.paid_status}
                </StatusBadge>
                {line.paid_date ? <small>{line.paid_date}</small> : null}
                {line.payment_reference ? (
                  <small>{line.payment_reference}</small>
                ) : null}
              </Stack>
            ),
          },
        ]}
        renderRowActions={(line) =>
          isDraft ? (
            <Button
              type="button"
              variant="quiet"
              aria-label={`Add one-time entry for ${line.employee_name}`}
              onClick={() => {
                setOneTimeLineId(String(line.id))
                goToStep(STEP_INPUTS)
              }}
            >
              One-time
            </Button>
          ) : (
            <Button
              type="button"
              variant="quiet"
              aria-label={`Download payslip for ${line.employee_name}`}
              onClick={() => void downloadPayslip(line)}
            >
              Payslip PDF
            </Button>
          )
        }
        renderExpandedRow={(line) => {
          const lineAdjustments = adjustmentsByLine.get(line.id) ?? []
          if (line.components.length === 0 && lineAdjustments.length === 0) {
            return <span>No earning/deduction components on this line.</span>
          }
          return (
            <Grid>
              <Stack>
                <strong>Components</strong>
                {line.components.length === 0 ? (
                  <span>No components on this line.</span>
                ) : (
                  <SummaryTable>
                    <caption>Components for {line.employee_name}</caption>
                    <thead>
                      <tr>
                        <th scope="col">Component</th>
                        <th scope="col">Kind</th>
                        <th scope="col">Amount</th>
                      </tr>
                    </thead>
                    <tbody>
                      {line.components.map((component, index) => (
                        <tr
                          key={`${component.kind}-${component.name}-${component.amount_minor}-${index}`}
                        >
                          <td>{component.name}</td>
                          <td>{component.kind}</td>
                          <td>{money(component.amount_minor)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </SummaryTable>
                )}
              </Stack>
              {lineAdjustments.length > 0 ? (
                <Stack>
                  <strong>Adjustments</strong>
                  <SummaryTable>
                    <caption>Adjustments for {line.employee_name}</caption>
                    <thead>
                      <tr>
                        <th scope="col">Description</th>
                        <th scope="col">Recorded</th>
                        <th scope="col">Amount</th>
                      </tr>
                    </thead>
                    <tbody>
                      {lineAdjustments.map((adjustment) => (
                        <tr key={adjustment.id}>
                          <td>{adjustment.description}</td>
                          <td>{adjustment.created_at}</td>
                          <td>{money(adjustment.amount_minor)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </SummaryTable>
                </Stack>
              ) : null}
            </Grid>
          )
        }}
      />

      {isFinalized && canAdjust ? (
        <PageSection
          title="Corrections (adjustments)"
          description="The finalized run itself never changes; record a correction as an adjustment against one line."
        >
          <Stack>
            <Grid>
              <FormField label="Employee">
                <Select
                  value={adjustmentLineId || String(run.lines[0]?.id ?? '')}
                  onChange={(event) => setAdjustmentLineId(event.target.value)}
                >
                  {run.lines.map((line) => (
                    <option key={line.id} value={line.id}>
                      {line.employee_name} ({line.code})
                    </option>
                  ))}
                </Select>
              </FormField>
              <FormField label="Description">
                <Input
                  value={adjustmentDescription}
                  placeholder="e.g. Correction: missed allowance"
                  onChange={(event) =>
                    setAdjustmentDescription(event.target.value)
                  }
                />
              </FormField>
              <FormField
                label={`Amount (${run.currency ?? company.currency})`}
                description="Use a negative amount to reduce net payable."
              >
                <Input
                  inputMode="decimal"
                  value={adjustmentAmount}
                  onChange={(event) => setAdjustmentAmount(event.target.value)}
                />
              </FormField>
            </Grid>
            <Inline>
              <Button
                type="button"
                variant="secondary"
                loading={busy}
                disabled={run.lines.length === 0}
                onClick={() => void runInline(addAdjustment)}
              >
                Record adjustment
              </Button>
            </Inline>
          </Stack>
        </PageSection>
      ) : null}
      <p>
        <small>
          Deductions are configurable/manual amounts from salary structures and
          one-time entries. This edition does not calculate statutory statutory
          tax automatically, and marking a line paid does not initiate a bank
          transfer.
        </small>
      </p>
    </Stack>
  )
}
