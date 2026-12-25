import {
  Alert,
  Button,
  FormField,
  Grid,
  Inline,
  Input,
  PageSection,
  Select,
  Stack,
} from '@syftnex/ui'
import { monthLabel } from '../../services/api'
import type { PayrollProcessState } from './usePayrollProcess'

export function InputsStep({ ctx }: { ctx: PayrollProcessState }) {
  const {
    company,
    canFinalize,
    run,
    busy,
    month,
    divisor,
    setDivisor,
    oneTimeLineId,
    setOneTimeLineId,
    oneTimeDescription,
    setOneTimeDescription,
    oneTimeKind,
    setOneTimeKind,
    oneTimeAmount,
    setOneTimeAmount,
    isDraft,
    isFinalized,
    recompute,
    addOneTime,
    runInline,
  } = ctx
  return (
    <Stack>
      <PageSection
        title="Payroll inputs"
        description="Daily rate = basic salary ÷ divisor. Visible and editable before finalization."
      >
        <Stack>
          <Grid>
            <FormField
              label="Unpaid absence divisor (days)"
              description={
                isFinalized
                  ? 'Locked when the run was finalized.'
                  : 'Continuing recomputes the draft when this value changed.'
              }
            >
              <Input
                required
                inputMode="numeric"
                disabled={isFinalized}
                value={divisor}
                onChange={(event) => setDivisor(event.target.value)}
              />
            </FormField>
            <FormField label="Payroll month">
              <Input
                disabled
                value={monthLabel(run?.month ?? month)}
                readOnly
              />
            </FormField>
          </Grid>
          {isDraft ? (
            <Inline>
              <Button
                type="button"
                variant="secondary"
                loading={busy}
                onClick={() => void recompute()}
              >
                Recompute now
              </Button>
              {!canFinalize ? (
                <span>
                  <small>
                    You can prepare and recompute drafts. Finalizing payroll
                    needs the “Finalize payroll” permission (Roles &amp;
                    permissions).
                  </small>
                </span>
              ) : null}
            </Inline>
          ) : null}
          {!run ? (
            <Alert tone="info" role="status">
              Continuing creates the draft and opens the preview. One-time
              entries (bonus, advance recovery) can then be added by returning
              to this Inputs step before finalizing.
            </Alert>
          ) : null}
        </Stack>
      </PageSection>

      {isDraft && run ? (
        <PageSection
          title="One-time entries"
          description="A single earning or deduction for one employee in this run only, for example an Eid bonus or advance recovery."
        >
          <Stack>
            <Grid>
              <FormField label="Employee">
                <Select
                  value={oneTimeLineId || String(run.lines[0]?.id ?? '')}
                  onChange={(event) => setOneTimeLineId(event.target.value)}
                >
                  {run.lines.map((line) => (
                    <option key={line.id} value={line.id}>
                      {line.employee_name} ({line.code})
                    </option>
                  ))}
                </Select>
              </FormField>
              <FormField label="Kind">
                <Select
                  value={oneTimeKind}
                  onChange={(event) => {
                    const value = event.target.value
                    if (value === 'earning' || value === 'deduction')
                      setOneTimeKind(value)
                  }}
                >
                  <option value="earning">Earning (addition)</option>
                  <option value="deduction">Deduction</option>
                </Select>
              </FormField>
              <FormField label="Description">
                <Input
                  value={oneTimeDescription}
                  placeholder="e.g. Eid bonus, Advance recovery"
                  onChange={(event) =>
                    setOneTimeDescription(event.target.value)
                  }
                />
              </FormField>
              <FormField label={`Amount (${run.currency ?? company.currency})`}>
                <Input
                  inputMode="decimal"
                  value={oneTimeAmount}
                  onChange={(event) => setOneTimeAmount(event.target.value)}
                />
              </FormField>
            </Grid>
            <Inline>
              <Button
                type="button"
                variant="secondary"
                loading={busy}
                disabled={run.lines.length === 0}
                onClick={() => void runInline(addOneTime)}
              >
                Add one-time entry
              </Button>
            </Inline>
          </Stack>
        </PageSection>
      ) : null}
    </Stack>
  )
}
