import { useState } from 'react'
import type { FormEvent } from 'react'
import {
  Alert,
  AppBrand,
  AppHeader,
  AuthPage,
  Button,
  Checkbox,
  FieldError,
  FormField,
  FormPage,
  Grid,
  Inline,
  Input,
  Label,
  PageContainer,
  PageSection,
  Select,
  Stack,
  SummaryTable,
  ThemeSwitcher,
  WorkflowStepper,
} from '@syftnex/ui'
import {
  api,
  COMPANY_TIMEZONES,
  errorMessage,
  WEEKDAYS,
} from '../../services/api'
import type { SessionResponse, SetupStatus } from '../../services/api'
import { ErrorAlert, Field, PRODUCT_BRANDING } from '../../shared/ui'

function AuthBrand() {
  return <AppBrand branding={PRODUCT_BRANDING} />
}

export function LoginPage({
  companyName,
  notice,
  onLogin,
}: {
  companyName: string | null
  notice: string | null
  onLogin: (session: SessionResponse) => void
}) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const session = await api<SessionResponse>('/auth/login', {
        method: 'POST',
        body: { username: username.trim(), password },
      })
      setPassword('')
      onLogin(session)
    } catch (caught) {
      setError(caught)
      setBusy(false)
    }
  }

  return (
    <AuthPage
      title="Sign in"
      brand={<AuthBrand />}
      appearance={<ThemeSwitcher />}
      description={
        companyName
          ? `Sign in to ${companyName}. Your data stays on this computer.`
          : 'Sign in with your local administrator account. Your data stays on this computer.'
      }
      footer="Offline · this computer only"
    >
      <Stack>
        {notice ? (
          <Alert tone="info" role="status">
            {notice}
          </Alert>
        ) : null}
        <ErrorAlert error={error} />
        <form onSubmit={(event) => void handleSubmit(event)}>
          <Stack>
            <Field label="Username">
              <Input
                required
                autoComplete="username"
                value={username}
                onChange={(event) => setUsername(event.target.value)}
              />
            </Field>
            <Field label="Password">
              <Input
                required
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
            </Field>
            <Button type="submit" variant="primary" loading={busy} fullWidth>
              Sign in
            </Button>
          </Stack>
        </form>
      </Stack>
    </AuthPage>
  )
}

const STEPS = ['Administrator', 'Company', 'Working days'] as const

/** FormPage heading per setup step; the stepper keeps the short labels. */
const STEP_PAGES = [
  {
    title: 'Administrator account',
    description:
      'Create the local administrator account first. It signs in on this computer only; there is no cloud account.',
  },
  {
    title: 'Company settings',
    description:
      'One company, on this computer, working offline. These settings can be changed later in Settings.',
  },
  {
    title: 'Working days & data',
    description:
      'Set the working week and confirm where company data is stored on this computer.',
  },
] as const

export function SetupWizard({
  status,
  onComplete,
}: {
  status?: SetupStatus | null
  onComplete: (session: SessionResponse) => void
}) {
  const [step, setStep] = useState(0)
  const [adminName, setAdminName] = useState('')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [companyName, setCompanyName] = useState('')
  const [currency, setCurrency] = useState('PKR')
  const [timezone, setTimezone] = useState('Asia/Karachi')
  const [workingDays, setWorkingDays] = useState<number[]>([1, 2, 3, 4, 5])
  const [dataDirConfirmed, setDataDirConfirmed] = useState(false)
  const [dataDir, setDataDir] = useState('')
  const [pendingSession, setPendingSession] = useState<SessionResponse | null>(
    null,
  )
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})

  function clearFieldError(name: string) {
    setFieldErrors((current) => {
      if (!(name in current)) return current
      const next = { ...current }
      delete next[name]
      return next
    })
  }

  function toggleDay(day: number) {
    clearFieldError('workingDays')
    setWorkingDays((current) =>
      current.includes(day)
        ? current.filter((value) => value !== day)
        : [...current, day].sort((a, b) => a - b),
    )
  }

  function validateStep(): Record<string, string> {
    const errors: Record<string, string> = {}
    if (step === 0) {
      if (!adminName.trim()) errors.adminName = 'Enter the administrator name.'
      if (!username.trim()) errors.username = 'Choose a username.'
      if (password.length < 8)
        errors.password = 'Password must be at least 8 characters.'
      if (password !== confirmPassword)
        errors.confirmPassword = 'Passwords do not match.'
    }
    if (step === 1) {
      if (!companyName.trim()) errors.companyName = 'Enter the company name.'
      if (!/^[A-Z]{3}$/.test(currency.trim().toUpperCase()))
        errors.currency = 'Currency must be a 3-letter code, for example PKR.'
    }
    if (step === 2) {
      if (workingDays.length === 0)
        errors.workingDays = 'Select at least one working day.'
      const chosen = dataDir.trim()
      if (
        chosen &&
        !chosen.startsWith('/') &&
        !/^[A-Za-z]:[\\/]/.test(chosen) &&
        !chosen.startsWith('\\\\')
      )
        errors.dataDir =
          'Data directory must be an absolute path, for example /home/you/SyftnexData or D:\\SyftnexData. Leave it blank to use the default.'
      if (!dataDirConfirmed)
        errors.dataDirConfirmed =
          'Please confirm that company data will be stored on this computer.'
    }
    return errors
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    const problems = validateStep()
    if (Object.keys(problems).length > 0) {
      setFieldErrors(problems)
      setError(null)
      return
    }
    setFieldErrors({})
    if (step < STEPS.length - 1) {
      setError(null)
      setStep(step + 1)
      return
    }
    setBusy(true)
    setError(null)
    try {
      const session = await api<SessionResponse>('/setup', {
        method: 'POST',
        body: {
          admin_name: adminName.trim(),
          username: username.trim(),
          password,
          company_name: companyName.trim(),
          currency: currency.trim().toUpperCase(),
          timezone,
          working_days: workingDays,
          data_dir_confirmed: dataDirConfirmed,
          ...(dataDir.trim() ? { data_dir: dataDir.trim() } : {}),
        },
      })
      setPassword('')
      setConfirmPassword('')
      if (session.restart_required || session.existing_database_detected) {
        // Surface the restart requirement before entering the app.
        setPendingSession(session)
        setBusy(false)
        return
      }
      onComplete(session)
    } catch (caught) {
      setError(errorMessage(caught))
      setBusy(false)
    }
  }

  if (pendingSession) {
    return (
      <AuthPage
        title="Restart required"
        brand={<AuthBrand />}
        appearance={<ThemeSwitcher />}
        description="Your company was created. The data directory you chose applies on next launch."
        footer="Offline · this computer only"
      >
        <Stack>
          <Alert tone="warning" role="status">
            Restart the application to start using the chosen data directory
            {pendingSession.data_dir ? ` (${pendingSession.data_dir})` : ''}.
            Until you restart, this session keeps using the current data
            directory.
          </Alert>
          {pendingSession.existing_database_detected ? (
            <Alert tone="info" role="status">
              An existing Syftnex HR &amp; Payroll database was found in that
              folder. It was not overwritten, and it is the database that will
              open after restart — sign in with the account from that existing
              database.
            </Alert>
          ) : (
            <p>
              The company database and files created during setup were copied to
              the chosen folder, ready for the next launch.
            </p>
          )}
          <SummaryTable aria-label="Setup summary">
            <tbody>
              <tr>
                <th scope="row">Company</th>
                <td>{pendingSession.company.name}</td>
              </tr>
              <tr>
                <th scope="row">Administrator</th>
                <td>{pendingSession.user.display_name}</td>
              </tr>
              {pendingSession.data_dir ? (
                <tr>
                  <th scope="row">Data directory</th>
                  <td>{pendingSession.data_dir}</td>
                </tr>
              ) : null}
              <tr>
                <th scope="row">Applies</th>
                <td>
                  {pendingSession.data_dir_applies === 'next_launch'
                    ? 'Next launch, after restart'
                    : 'Current launch'}
                </td>
              </tr>
            </tbody>
          </SummaryTable>
          <Button
            type="button"
            variant="primary"
            fullWidth
            onClick={() => onComplete(pendingSession)}
          >
            Continue to the application
          </Button>
        </Stack>
      </AuthPage>
    )
  }

  const page = STEP_PAGES[step] ?? STEP_PAGES[0]

  // Full-page FormPage composition per step (FormField + PageSection +
  // Grid, footer Back/Continue) instead of the narrow auth card, so the
  // stepper labels and two-column fields have room. No custom CSS,
  // className or style: AppHeader + PageContainer + FormPage only.
  return (
    <>
      {/* leading, not brand: the header brand slot is hidden on desktop */}
      <AppHeader leading={<AuthBrand />} trailing={<ThemeSwitcher />} />
      <main>
        <PageContainer width="narrow">
          <Stack>
            <FormPage
              title={page.title}
              description={page.description}
              noValidate
              onSubmit={(event) => void handleSubmit(event)}
              tabs={
                <WorkflowStepper
                  label="Setup progress"
                  orientation="horizontal"
                  compactLayout="two-column"
                  showProgressSummary
                  steps={STEPS.map((label, index) => ({
                    id: label,
                    label,
                    status:
                      index < step
                        ? ('completed' as const)
                        : index === step
                          ? ('current' as const)
                          : ('pending' as const),
                  }))}
                  onStepSelect={(_step, index) => {
                    if (index < step) {
                      setError(null)
                      setFieldErrors({})
                      setStep(index)
                    }
                  }}
                />
              }
              footer={
                <>
                  <span>
                    Step {step + 1} of {STEPS.length} · Offline · this computer
                    only
                  </span>
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={step === 0 || busy}
                    onClick={() => {
                      setError(null)
                      setFieldErrors({})
                      setStep(step - 1)
                    }}
                  >
                    Back
                  </Button>
                  <Button type="submit" variant="primary" loading={busy}>
                    {step < STEPS.length - 1 ? 'Continue' : 'Create company'}
                  </Button>
                </>
              }
            >
              <Stack>
                {status?.restart_required ? (
                  <Alert tone="warning" role="status">
                    A different data directory is configured
                    {status.configured_data_dir
                      ? ` (${status.configured_data_dir})`
                      : ''}{' '}
                    and will apply on next launch. Restart the application to
                    use it before setting up, or continue with the current
                    directory
                    {status.data_dir ? ` (${status.data_dir})` : ''}.
                  </Alert>
                ) : null}
                {Object.keys(fieldErrors).length > 0 ? (
                  <Alert tone="error" role="alert">
                    <strong>
                      Resolve {Object.keys(fieldErrors).length}{' '}
                      {Object.keys(fieldErrors).length === 1
                        ? 'issue'
                        : 'issues'}{' '}
                      before continuing
                    </strong>
                    <ul>
                      {Object.values(fieldErrors).map((message) => (
                        <li key={message}>{message}</li>
                      ))}
                    </ul>
                  </Alert>
                ) : null}
                {error ? (
                  <Alert tone="error" role="alert">
                    {error}
                  </Alert>
                ) : null}
                {step === 0 ? (
                  <PageSection
                    title="Administrator"
                    description="This account has full access, including company settings, payroll finalization and backups."
                  >
                    <Stack>
                      <Grid>
                        <FormField
                          label="Administrator name"
                          {...(fieldErrors.adminName
                            ? { error: fieldErrors.adminName }
                            : {})}
                        >
                          <Input
                            required
                            autoComplete="name"
                            placeholder="e.g. Sarah Khan"
                            value={adminName}
                            onChange={(event) => {
                              clearFieldError('adminName')
                              setAdminName(event.target.value)
                            }}
                          />
                        </FormField>
                        <FormField
                          label="Username"
                          description="Used to sign in on this computer."
                          {...(fieldErrors.username
                            ? { error: fieldErrors.username }
                            : {})}
                        >
                          <Input
                            required
                            autoComplete="username"
                            placeholder="e.g. admin"
                            value={username}
                            onChange={(event) => {
                              clearFieldError('username')
                              setUsername(event.target.value)
                            }}
                          />
                        </FormField>
                      </Grid>
                      <Grid>
                        <FormField
                          label="Password"
                          description="At least 8 characters."
                          {...(fieldErrors.password
                            ? { error: fieldErrors.password }
                            : {})}
                        >
                          <Input
                            required
                            type="password"
                            autoComplete="new-password"
                            value={password}
                            onChange={(event) => {
                              clearFieldError('password')
                              setPassword(event.target.value)
                            }}
                          />
                        </FormField>
                        <FormField
                          label="Confirm password"
                          {...(fieldErrors.confirmPassword
                            ? { error: fieldErrors.confirmPassword }
                            : {})}
                        >
                          <Input
                            required
                            type="password"
                            autoComplete="new-password"
                            value={confirmPassword}
                            onChange={(event) => {
                              clearFieldError('confirmPassword')
                              setConfirmPassword(event.target.value)
                            }}
                          />
                        </FormField>
                      </Grid>
                    </Stack>
                  </PageSection>
                ) : null}
                {step === 1 ? (
                  <PageSection
                    title="Company profile"
                    description="Shown on payslips and reports. Address, phone, email and logo can be added later in Settings."
                  >
                    <Stack>
                      <FormField
                        label="Company name"
                        description="The legal or trading name used on payslips."
                        {...(fieldErrors.companyName
                          ? { error: fieldErrors.companyName }
                          : {})}
                      >
                        <Input
                          required
                          autoComplete="organization"
                          placeholder="e.g. Northwind Traders"
                          value={companyName}
                          onChange={(event) => {
                            clearFieldError('companyName')
                            setCompanyName(event.target.value)
                          }}
                        />
                      </FormField>
                      <Grid>
                        <FormField
                          label="Currency"
                          description="3-letter code. Salaries are stored in minor units (paisa for PKR)."
                          {...(fieldErrors.currency
                            ? { error: fieldErrors.currency }
                            : {})}
                        >
                          <Input
                            required
                            maxLength={3}
                            autoComplete="off"
                            placeholder="PKR"
                            value={currency}
                            onChange={(event) => {
                              clearFieldError('currency')
                              setCurrency(event.target.value.toUpperCase())
                            }}
                          />
                        </FormField>
                        <FormField
                          label="Time zone"
                          description="Used for attendance dates and payroll months."
                        >
                          <Select
                            value={timezone}
                            onChange={(event) =>
                              setTimezone(event.target.value)
                            }
                          >
                            {COMPANY_TIMEZONES.map((zone) => (
                              <option key={zone} value={zone}>
                                {zone}
                              </option>
                            ))}
                          </Select>
                        </FormField>
                      </Grid>
                      <Alert tone="info" role="status">
                        Payroll runs monthly. The unpaid-absence divisor and
                        auto-lock can be adjusted later in Settings.
                      </Alert>
                    </Stack>
                  </PageSection>
                ) : null}
                {step === 2 ? (
                  <Stack>
                    <PageSection
                      title="Working week"
                      description="Days outside the working week count as weekly holidays. You can change this later in Settings."
                    >
                      <Stack>
                        <Label id="working-days-label">Working days</Label>
                        <Inline
                          role="group"
                          aria-labelledby="working-days-label"
                        >
                          {WEEKDAYS.map((label, day) => (
                            <Inline key={label}>
                              <Checkbox
                                id={`setup-working-day-${day}`}
                                checked={workingDays.includes(day)}
                                onChange={() => toggleDay(day)}
                              />
                              <Label htmlFor={`setup-working-day-${day}`}>
                                {label.slice(0, 3)}
                              </Label>
                            </Inline>
                          ))}
                        </Inline>
                        {fieldErrors.workingDays ? (
                          <FieldError>{fieldErrors.workingDays}</FieldError>
                        ) : null}
                      </Stack>
                    </PageSection>
                    <PageSection
                      title="Data storage"
                      description="Company data stays in a folder on this computer. Keep backups from Settings."
                    >
                      <Stack>
                        <FormField
                          label="Data directory (optional)"
                          description={
                            status?.data_dir
                              ? `Leave blank to use the default: ${status.data_dir}. Enter an absolute path on this computer (for example a larger drive) to store company data there instead; a different folder applies on next launch and requires a restart.`
                              : 'Leave blank to use the default folder on this computer. Enter an absolute path to store company data elsewhere; a different folder applies on next launch and requires a restart.'
                          }
                          {...(fieldErrors.dataDir
                            ? { error: fieldErrors.dataDir }
                            : {})}
                        >
                          <Input
                            value={dataDir}
                            placeholder={
                              status?.data_dir ?? 'Default data directory'
                            }
                            autoComplete="off"
                            onChange={(event) => {
                              clearFieldError('dataDir')
                              setDataDir(event.target.value)
                            }}
                          />
                        </FormField>
                        <Stack>
                          <Inline>
                            <Checkbox
                              id="setup-data-dir-confirmed"
                              checked={dataDirConfirmed}
                              aria-invalid={Boolean(
                                fieldErrors.dataDirConfirmed,
                              )}
                              onChange={(event) => {
                                clearFieldError('dataDirConfirmed')
                                setDataDirConfirmed(event.target.checked)
                              }}
                            />
                            <Label htmlFor="setup-data-dir-confirmed">
                              I understand company data is stored locally on
                              this computer and I am responsible for keeping
                              backups.
                            </Label>
                          </Inline>
                          {fieldErrors.dataDirConfirmed ? (
                            <FieldError>
                              {fieldErrors.dataDirConfirmed}
                            </FieldError>
                          ) : null}
                        </Stack>
                      </Stack>
                    </PageSection>
                  </Stack>
                ) : null}
              </Stack>
            </FormPage>
          </Stack>
        </PageContainer>
      </main>
    </>
  )
}
