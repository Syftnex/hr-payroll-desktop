import { Alert } from '@syftnex/ui'
import type { PayrollRun, PayrollWarning } from '../../services/api'

export function warningText(warning: PayrollWarning): string {
  if (typeof warning === 'string') return warning
  const base = warning.message ?? warning.detail ?? 'Payroll warning'
  return warning.employee_name ? `${warning.employee_name}: ${base}` : base
}

/**
 * Full-page payroll process steps (WorkflowStepper, docs/api.md):
 * Review attendance -> Inputs -> Preview -> Finalize -> Payslips -> Paid.
 * Completed steps are navigable; the host validates every Back/Advance
 * transition and supplies new step statuses. No modal is used for the
 * process — creating a run, one-time entries, adjustments and payment
 * marking are all inline in their step.
 */
export const PAYROLL_STEPS = [
  {
    id: 'attendance',
    label: 'Review attendance',
    description: 'Absences & unpaid leave',
  },
  { id: 'inputs', label: 'Inputs', description: 'Divisor & one-time entries' },
  { id: 'preview', label: 'Preview', description: 'Check lines & totals' },
  { id: 'finalize', label: 'Finalize', description: 'Lock the run' },
  { id: 'payslips', label: 'Payslips', description: 'Download PDFs' },
  { id: 'paid', label: 'Paid', description: 'Record payment' },
] as const

export const STEP_ATTENDANCE = 0

export const STEP_INPUTS = 1

export const STEP_PREVIEW = 2

export const STEP_FINALIZE = 3

export const STEP_PAYSLIPS = 4

export const STEP_PAID = 5

export function PayrollWarnings({ run }: { run: PayrollRun | null }) {
  if (!run || (run.warnings.length === 0 && !run.outdated)) return null
  return (
    <Alert tone="warning" role="status">
      <strong>Review before finalizing:</strong>
      <ul>
        {run.outdated ? (
          <li>
            This draft is outdated: attendance, leave or salary changed after it
            was generated. Recompute it before finalizing.
          </li>
        ) : null}
        {run.warnings.map((warning) => (
          <li key={warningText(warning)}>{warningText(warning)}</li>
        ))}
      </ul>
    </Alert>
  )
}
