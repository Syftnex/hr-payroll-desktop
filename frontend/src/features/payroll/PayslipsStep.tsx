import {
  Alert,
  Button,
  PageSection,
  Stack,
  StatusBadge,
  SummaryTable,
} from '@syftnex/ui'
import { monthLabel } from '../../services/api'
import type { PayrollProcessState } from './usePayrollProcess'

export function PayslipsStep({ ctx }: { ctx: PayrollProcessState }) {
  const { run, isFinalized, money, downloadPayslip } = ctx
  if (!run) return null
  return (
    <PageSection
      title="Payslips"
      description="Download a PDF payslip per employee. Payslips include the company logo and contact details when set in Settings."
    >
      <Stack>
        {!isFinalized ? (
          <Alert tone="warning" role="status">
            Finalize the run before issuing payslips.
          </Alert>
        ) : (
          <SummaryTable>
            <caption>Payslips for {monthLabel(run.month)}</caption>
            <thead>
              <tr>
                <th scope="col">Employee</th>
                <th scope="col">Code</th>
                <th scope="col">Net</th>
                <th scope="col">Payment</th>
                <th scope="col">Payslip</th>
              </tr>
            </thead>
            <tbody>
              {run.lines.map((line) => (
                <tr key={line.id}>
                  <th scope="row">{line.employee_name}</th>
                  <td>{line.code}</td>
                  <td>{money(line.net_minor)}</td>
                  <td>
                    <StatusBadge
                      tone={line.paid_status === 'paid' ? 'success' : 'neutral'}
                    >
                      {line.paid_status}
                    </StatusBadge>
                  </td>
                  <td>
                    <Button
                      type="button"
                      variant="quiet"
                      aria-label={`Download payslip for ${line.employee_name}`}
                      onClick={() => void downloadPayslip(line)}
                    >
                      Payslip PDF
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </SummaryTable>
        )}
      </Stack>
    </PageSection>
  )
}
