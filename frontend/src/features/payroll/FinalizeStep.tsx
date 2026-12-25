import {
  Alert,
  Checkbox,
  Inline,
  Label,
  PageSection,
  Stack,
  StatusBadge,
  SummaryTable,
} from '@syftnex/ui'
import { monthLabel } from '../../services/api'
import type { PayrollProcessState } from './usePayrollProcess'
import { PayrollWarnings } from './payrollSteps'

export function FinalizeStep({ ctx }: { ctx: PayrollProcessState }) {
  const {
    canFinalize,
    run,
    finalizeConfirm,
    setFinalizeConfirm,
    isDraft,
    money,
  } = ctx
  if (!run) return null
  return (
    <PageSection
      title="Finalize payroll"
      description="Check the totals once more. Finalizing locks this run."
    >
      <Stack>
        <PayrollWarnings run={run} />
        <SummaryTable aria-label="Finalize summary">
          <tbody>
            <tr>
              <th scope="row">Period</th>
              <td>{monthLabel(run.month)}</td>
            </tr>
            <tr>
              <th scope="row">Employees</th>
              <td>{run.lines.length}</td>
            </tr>
            <tr>
              <th scope="row">Gross earnings</th>
              <td>{money(run.totals.gross_minor)}</td>
            </tr>
            <tr>
              <th scope="row">Total deductions</th>
              <td>{money(run.totals.deductions_minor)}</td>
            </tr>
            <tr>
              <th scope="row">Net payable</th>
              <td>
                <strong>{money(run.totals.net_minor)}</strong>
              </td>
            </tr>
            <tr>
              <th scope="row">Status</th>
              <td>
                <StatusBadge tone={isDraft ? 'warning' : 'success'}>
                  {run.status}
                </StatusBadge>
              </td>
            </tr>
          </tbody>
        </SummaryTable>
        {isDraft ? (
          <Stack>
            {!canFinalize ? (
              <Alert tone="warning" role="status">
                Your role does not include finalizing payroll. You can prepare
                and recompute drafts.
              </Alert>
            ) : null}
            <Inline>
              <Checkbox
                id="payroll-finalize-confirm"
                checked={finalizeConfirm}
                disabled={!canFinalize}
                onChange={(event) => setFinalizeConfirm(event.target.checked)}
              />
              <Label htmlFor="payroll-finalize-confirm">
                I understand a finalized run becomes read-only; corrections are
                recorded as adjustments, never silent edits. Payslips can be
                downloaded after finalizing.
              </Label>
            </Inline>
          </Stack>
        ) : (
          <Alert tone="success" role="status">
            This run is finalized. Continue to download payslips, then record
            payment. Corrections are adjustments in the Preview step.
          </Alert>
        )}
      </Stack>
    </PageSection>
  )
}
