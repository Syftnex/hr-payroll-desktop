import { useState } from 'react'
import {
  Alert,
  Button,
  Checkbox,
  FormField,
  Grid,
  Inline,
  Input,
  Label,
  PageSection,
  RadioGroup,
  Select,
  Stack,
  Textarea,
} from '@syftnex/ui'
import {
  api,
  COMPANY_TIMEZONES,
  errorMessage,
  WEEKDAYS,
} from '../../services/api'
import type { Company } from '../../services/api'

export function CompanyForm({
  company,
  readOnly = false,
  onSaved,
}: {
  company: Company
  readOnly?: boolean
  onSaved: (company: Company) => void
}) {
  const [form, setForm] = useState({
    name: company.name,
    address: company.address ?? '',
    phone: company.phone ?? '',
    email: company.email ?? '',
    currency: company.currency,
    timezone: company.timezone,
    unpaid_divisor_days: String(company.unpaid_divisor_days),
    // Tolerate backends that do not return the field yet.
    unpaid_leave_day_count: company.unpaid_leave_day_count ?? 'working',
    auto_lock_minutes: String(company.auto_lock_minutes),
  })
  const [workingDays, setWorkingDays] = useState<number[]>(company.working_days)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)

  // Re-sync the form when the saved company changes (adjusting
  // state during render, per React docs, instead of in an effect).
  const [formFor, setFormFor] = useState(company)
  if (company !== formFor) {
    setFormFor(company)
    setForm({
      name: company.name,
      address: company.address ?? '',
      phone: company.phone ?? '',
      email: company.email ?? '',
      currency: company.currency,
      timezone: company.timezone,
      unpaid_divisor_days: String(company.unpaid_divisor_days),
      unpaid_leave_day_count: company.unpaid_leave_day_count ?? 'working',
      auto_lock_minutes: String(company.auto_lock_minutes),
    })
    setWorkingDays(company.working_days)
  }

  const set = (key: keyof typeof form) => (value: string) =>
    setForm((current) => ({ ...current, [key]: value }))

  async function handleSave() {
    setError(null)
    if (!form.name.trim()) {
      setError(new Error('Company name is required.'))
      return
    }
    if (workingDays.length === 0) {
      setError(new Error('Select at least one working day.'))
      return
    }
    const divisor = Number(form.unpaid_divisor_days)
    const autoLock = Number(form.auto_lock_minutes)
    if (!Number.isInteger(divisor) || divisor < 1 || divisor > 366) {
      setError(
        new Error('Unpaid divisor must be a whole number of days (1–366).'),
      )
      return
    }
    if (!Number.isInteger(autoLock) || autoLock < 0 || autoLock > 1440) {
      setError(
        new Error(
          'Auto-lock must be a whole number of minutes, 0–1440 (0 = off).',
        ),
      )
      return
    }
    if (!/^[A-Z]{3}$/.test(form.currency.trim().toUpperCase())) {
      setError(new Error('Currency must be a 3-letter code, for example PKR.'))
      return
    }
    setBusy(true)
    try {
      const saved = await api<Company>('/company', {
        method: 'PUT',
        body: {
          name: form.name.trim(),
          address: form.address.trim() || null,
          phone: form.phone.trim() || null,
          email: form.email.trim() || null,
          currency: form.currency.trim().toUpperCase(),
          timezone: form.timezone,
          working_days: workingDays,
          unpaid_divisor_days: divisor,
          unpaid_leave_day_count: form.unpaid_leave_day_count,
          auto_lock_minutes: autoLock,
        },
      })
      onSaved(saved)
    } catch (caught) {
      setError(caught)
    } finally {
      setBusy(false)
    }
  }

  return (
    <PageSection title="Company">
      <Stack>
        {error ? (
          <Alert tone="error" role="alert">
            {errorMessage(error)}
          </Alert>
        ) : null}
        {readOnly ? (
          <Alert tone="info" role="status">
            You are signed in as an operator, so company settings are view-only.
            An administrator can change them.
          </Alert>
        ) : null}
        <Grid>
          <FormField label="Company name">
            <Input
              disabled={readOnly}
              required
              value={form.name}
              onChange={(event) => set('name')(event.target.value)}
            />
          </FormField>
          <FormField label="Phone">
            <Input
              disabled={readOnly}
              type="tel"
              value={form.phone}
              onChange={(event) => set('phone')(event.target.value)}
            />
          </FormField>
          <FormField label="Email">
            <Input
              disabled={readOnly}
              type="email"
              value={form.email}
              onChange={(event) => set('email')(event.target.value)}
            />
          </FormField>
          <FormField label="Currency">
            <Input
              disabled={readOnly}
              maxLength={3}
              value={form.currency}
              onChange={(event) =>
                set('currency')(event.target.value.toUpperCase())
              }
            />
          </FormField>
          <FormField label="Time zone">
            <Select
              disabled={readOnly}
              value={form.timezone}
              onChange={(event) => set('timezone')(event.target.value)}
            >
              {((COMPANY_TIMEZONES as readonly string[]).includes(form.timezone)
                ? COMPANY_TIMEZONES
                : [form.timezone, ...COMPANY_TIMEZONES]
              ).map((zone) => (
                <option key={zone} value={zone}>
                  {zone}
                </option>
              ))}
            </Select>
          </FormField>
          <FormField
            label="Unpaid absence divisor (days)"
            description="Default daily-rate divisor for new payroll runs."
          >
            <Input
              disabled={readOnly}
              inputMode="numeric"
              value={form.unpaid_divisor_days}
              onChange={(event) =>
                set('unpaid_divisor_days')(event.target.value)
              }
            />
          </FormField>
          <FormField
            label="Auto-lock after (minutes)"
            description="0 disables automatic locking."
          >
            <Input
              disabled={readOnly}
              inputMode="numeric"
              value={form.auto_lock_minutes}
              onChange={(event) => set('auto_lock_minutes')(event.target.value)}
            />
          </FormField>
        </Grid>
        <Stack>
          <RadioGroup
            legend="Unpaid leave counting"
            name="unpaid-leave-basis"
            value={form.unpaid_leave_day_count}
            disabled={readOnly}
            onChange={(event) =>
              setForm((current) => ({
                ...current,
                unpaid_leave_day_count:
                  event.target.value === 'calendar' ? 'calendar' : 'working',
              }))
            }
            options={[
              { value: 'working', label: 'Working days only' },
              { value: 'calendar', label: 'Calendar days' },
            ]}
          />
          <p>
            <small>
              How approved unpaid leave is counted when payroll deducts it:
              working days only counts the working days in the leave period;
              calendar days counts every day in the period, including weekly
              holidays. This applies to new payroll calculations and never
              rewrites finalized runs.
            </small>
          </p>
        </Stack>
        <FormField label="Address">
          <Textarea
            disabled={readOnly}
            rows={2}
            value={form.address}
            onChange={(event) => set('address')(event.target.value)}
          />
        </FormField>
        <Stack>
          <Label id="settings-working-days-label">Working days</Label>
          <Inline role="group" aria-labelledby="settings-working-days-label">
            {WEEKDAYS.map((label, day) => (
              <Inline key={label}>
                <Checkbox
                  disabled={readOnly}
                  id={`settings-working-day-${day}`}
                  checked={workingDays.includes(day)}
                  onChange={() =>
                    setWorkingDays((current) =>
                      current.includes(day)
                        ? current.filter((value) => value !== day)
                        : [...current, day].sort((a, b) => a - b),
                    )
                  }
                />
                <Label htmlFor={`settings-working-day-${day}`}>
                  {label.slice(0, 3)}
                </Label>
              </Inline>
            ))}
          </Inline>
        </Stack>
        <p>
          <small>
            Changing currency or payroll settings never rewrites previously
            finalized payroll records.
          </small>
        </p>
        {!readOnly ? (
          <Inline>
            <Button
              type="button"
              variant="primary"
              loading={busy}
              onClick={() => void handleSave()}
            >
              Save company settings
            </Button>
          </Inline>
        ) : null}
      </Stack>
    </PageSection>
  )
}
