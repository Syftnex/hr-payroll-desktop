import {
  Button,
  ErrorState,
  Inline,
  PageHeader,
  Spinner,
  Stack,
  StatusBadge,
  WorkflowStepper,
} from '@syftnex/ui'
import { errorMessage, monthLabel } from '../../services/api'
import type { Company } from '../../services/api'
import { ErrorAlert } from '../../shared/ui'
import { usePayrollProcess } from './usePayrollProcess'
import {
  PAYROLL_STEPS,
  STEP_ATTENDANCE,
  STEP_INPUTS,
  STEP_PREVIEW,
  STEP_FINALIZE,
  STEP_PAYSLIPS,
  STEP_PAID,
} from './payrollSteps'
import { AttendanceStep } from './AttendanceStep'
import { InputsStep } from './InputsStep'
import { PreviewStep } from './PreviewStep'
import { FinalizeStep } from './FinalizeStep'
import { PayslipsStep } from './PayslipsStep'
import { PaidStep } from './PaidStep'

export function PayrollProcess(props: {
  company: Company
  canFinalize: boolean
  canAdjust: boolean
  canRecordPayment: boolean
  initialRunId: number | null
  onBack: () => void
}) {
  const ctx = usePayrollProcess(props)
  const {
    run,
    runId,
    step,
    furthest,
    busy,
    actionError,
    runLoading,
    shownRunError,
    advanceLabel,
    steps,
    goToStep,
    advance,
    runInline,
    refreshRun,
  } = ctx
  const { isDraft, onBack } = ctx
  return (
    <Stack>
      <PageHeader
        title={run ? `Payroll — ${monthLabel(run.month)}` : 'New payroll run'}
        description={
          run
            ? `${run.status === 'draft' ? 'Draft — review attendance and inputs, check the preview, then finalize.' : 'Finalized — read-only; use adjustments for corrections.'} Unpaid divisor: ${run.unpaid_divisor_days} days.`
            : 'Review attendance, set inputs, then preview the draft calculation.'
        }
      >
        {run ? (
          <StatusBadge tone={isDraft ? 'warning' : 'success'}>
            {run.status}
          </StatusBadge>
        ) : null}
        <Button type="button" variant="secondary" onClick={onBack}>
          Back to payroll list
        </Button>
      </PageHeader>

      <WorkflowStepper
        label="Payroll process"
        orientation="horizontal"
        compactLayout="two-column"
        showProgressSummary
        steps={steps}
        onStepSelect={(_step, index) => {
          if (index <= furthest && index !== step) goToStep(index)
        }}
      />

      <ErrorAlert error={actionError} />
      {runLoading && !run ? (
        <Inline role="status">
          <Spinner aria-label="Loading payroll run" /> Loading payroll run…
        </Inline>
      ) : null}
      {shownRunError && !run ? (
        <Stack>
          <ErrorState>{errorMessage(shownRunError)}</ErrorState>
          {runId !== null ? (
            <Inline>
              <Button
                type="button"
                variant="secondary"
                onClick={() =>
                  void runInline(async () => {
                    await refreshRun(runId)
                  })
                }
              >
                Retry
              </Button>
            </Inline>
          ) : null}
        </Stack>
      ) : null}

      {step === STEP_ATTENDANCE ? <AttendanceStep ctx={ctx} /> : null}
      {step === STEP_INPUTS ? <InputsStep ctx={ctx} /> : null}
      {step === STEP_PREVIEW && run ? <PreviewStep ctx={ctx} /> : null}
      {step === STEP_FINALIZE && run ? <FinalizeStep ctx={ctx} /> : null}
      {step === STEP_PAYSLIPS && run ? <PayslipsStep ctx={ctx} /> : null}
      {step === STEP_PAID && run ? <PaidStep ctx={ctx} /> : null}

      <Inline>
        <Button
          type="button"
          variant="secondary"
          disabled={step === STEP_ATTENDANCE || busy}
          onClick={() => goToStep(step - 1)}
        >
          Back
        </Button>
        <Button
          type="button"
          variant="primary"
          loading={busy}
          disabled={runLoading && !run && step !== STEP_ATTENDANCE}
          onClick={() => void advance()}
        >
          {advanceLabel}
        </Button>
        <span>
          <small>
            Step {step + 1} of {PAYROLL_STEPS.length}:{' '}
            {PAYROLL_STEPS[step]?.label}. Completed steps above are navigable.
          </small>
        </span>
      </Inline>
    </Stack>
  )
}
