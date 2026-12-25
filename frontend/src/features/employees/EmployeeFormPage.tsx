import { useState } from 'react'
import type { FormEvent } from 'react'
import {
  Alert,
  Button,
  DatePicker,
  FormField,
  Grid,
  Inline,
  Input,
  PageSection,
  Select,
  Skeleton,
  Stack,
  StatusBadge,
  Textarea,
  toast,
  WorkspacePage,
} from '@syftnex/ui'
import { ArrowLeft } from 'lucide-react'
import { api, errorMessage } from '../../services/api'
import type { Employee } from '../../services/api'
import { ErrorBlock, useLoad } from '../../shared/ui'

/**
 * Employee sub-routes under the grouped shell's Employees item.
 * Hash paths keep the desktop app router-free, matching the existing
 * `#employees` navigation hrefs:
 *   #employees            list
 *   #employees/new        add employee page
 *   #employees/:id/edit   edit employee page
 */
export type EmployeeRoute =
  | { kind: 'list' }
  | { kind: 'new' }
  | { kind: 'edit'; id: number; name?: string }

export function employeeRoutePath(route: EmployeeRoute): string {
  if (route.kind === 'new') return '#employees/new'
  if (route.kind === 'edit') return `#employees/${route.id}/edit`
  return '#employees'
}

export function parseEmployeeRoute(hash: string): EmployeeRoute | null {
  if (hash === '#employees') return { kind: 'list' }
  if (hash === '#employees/new') return { kind: 'new' }
  const edit = /^#employees\/(\d+)\/edit$/.exec(hash)
  if (edit) return { kind: 'edit', id: Number(edit[1]) }
  return null
}

interface EmployeeForm {
  code: string
  name: string
  phone: string
  email: string
  joining_date: string
  department: string
  designation: string
  salary_basis: string
  cnic: string
  address: string
  bank_details: string
  emergency_contact: string
}

const EMPTY_FORM: EmployeeForm = {
  code: '',
  name: '',
  phone: '',
  email: '',
  joining_date: '',
  department: '',
  designation: '',
  salary_basis: 'monthly',
  cnic: '',
  address: '',
  bank_details: '',
  emergency_contact: '',
}

function toForm(employee: Employee): EmployeeForm {
  return {
    code: employee.code,
    name: employee.name,
    phone: employee.phone ?? '',
    email: employee.email ?? '',
    joining_date: employee.joining_date ?? '',
    department: employee.department ?? '',
    designation: employee.designation ?? '',
    salary_basis: employee.salary_basis || 'monthly',
    cnic: employee.cnic ?? '',
    address: employee.address ?? '',
    bank_details: employee.bank_details ?? '',
    emergency_contact: employee.emergency_contact ?? '',
  }
}

function toPayload(
  form: EmployeeForm,
  status: Employee['status'],
): Record<string, string | null> {
  const optional = (value: string) => (value.trim() ? value.trim() : null)
  return {
    status,
    code: optional(form.code),
    name: form.name.trim(),
    phone: optional(form.phone),
    email: optional(form.email),
    joining_date: optional(form.joining_date),
    department: optional(form.department),
    designation: optional(form.designation),
    salary_basis: form.salary_basis,
    cnic: optional(form.cnic),
    address: optional(form.address),
    bank_details: optional(form.bank_details),
    emergency_contact: optional(form.emergency_contact),
  }
}

/**
 * Add / edit employee as a full-width page, replacing the former modal
 * form. WorkspacePage (not FormPage, whose package composition caps the
 * form at 850px) matches the Settings forms: full-width PageSections
 * with two-column Grid fields inside the shell's full content width.
 * Breadcrumbs live in the AppShell header; this page carries the title,
 * status, back action and the native form actions.
 */
export function EmployeeFormPage({
  route,
  onBack,
}: {
  route: Exclude<EmployeeRoute, { kind: 'list' }>
  onBack: () => void
}) {
  const editingId = route.kind === 'edit' ? route.id : null
  const [form, setForm] = useState<EmployeeForm>(EMPTY_FORM)
  const [busy, setBusy] = useState(false)
  const [submitError, setSubmitError] = useState<unknown>(null)

  const employeeLoad = useLoad<Employee | null>(
    () =>
      editingId === null
        ? Promise.resolve(null)
        : api<Employee>(`/employees/${editingId}`),
    [editingId],
  )
  const employee = employeeLoad.data

  // Populate the form when the employee loads (adjusting state
  // during render, per React docs, instead of in an effect).
  const [formFor, setFormFor] = useState(employee)
  if (employee !== formFor) {
    setFormFor(employee)
    if (employee) setForm(toForm(employee))
  }

  const set = (key: keyof EmployeeForm) => (value: string) =>
    setForm((current) => ({ ...current, [key]: value }))

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    setSubmitError(null)
    if (!form.name.trim()) {
      setSubmitError(new Error('Employee name is required.'))
      return
    }
    setBusy(true)
    try {
      if (editingId !== null) {
        await api(`/employees/${editingId}`, {
          method: 'PUT',
          body: toPayload(form, employee?.status ?? 'active'),
        })
        toast.success(`${form.name.trim()} updated.`)
      } else {
        await api('/employees', {
          method: 'POST',
          body: toPayload(form, 'active'),
        })
        toast.success(
          `${form.name.trim()} added. Open the record to set salary.`,
        )
      }
      onBack()
    } catch (caught) {
      setSubmitError(caught)
      setBusy(false)
    }
  }

  const title =
    route.kind === 'new'
      ? 'Add employee'
      : `Edit ${employee?.name ?? route.name ?? 'employee'}`
  const description =
    route.kind === 'new'
      ? 'Create the employee profile. Salary structure is set afterwards from the employee record.'
      : employee
        ? `${employee.code} · ${employee.designation ?? 'No designation'} · ${employee.department ?? 'No department'}`
        : 'Loading employee profile…'

  return (
    <WorkspacePage
      title={title}
      description={description}
      actions={
        <>
          {employee ? (
            <StatusBadge
              tone={employee.status === 'active' ? 'success' : 'neutral'}
            >
              {employee.status === 'active' ? 'Active' : 'Archived'}
            </StatusBadge>
          ) : null}
          <Button
            type="button"
            variant="secondary"
            leadingIcon={<ArrowLeft aria-hidden="true" />}
            onClick={onBack}
            disabled={busy}
          >
            Back to employees
          </Button>
        </>
      }
    >
      <form
        aria-label={title}
        noValidate
        onSubmit={(event) => void handleSubmit(event)}
      >
        <Stack>
          {submitError ? (
            <Alert tone="error" role="alert">
              {errorMessage(submitError)}
            </Alert>
          ) : null}
          {editingId !== null && employeeLoad.loading && !employee ? (
            <Stack aria-label="Loading employee">
              <Skeleton />
              <Skeleton />
              <Skeleton />
            </Stack>
          ) : null}
          {editingId !== null && employeeLoad.error && !employee ? (
            <ErrorBlock
              error={employeeLoad.error}
              onRetry={employeeLoad.reload}
            />
          ) : null}

          <PageSection title="Personal details">
            <Grid>
              <FormField label="Full name">
                <Input
                  required
                  value={form.name}
                  onChange={(event) => set('name')(event.target.value)}
                />
              </FormField>
              <FormField
                label="Employee code"
                description="Leave blank to generate automatically."
              >
                <Input
                  value={form.code}
                  onChange={(event) => set('code')(event.target.value)}
                />
              </FormField>
              <FormField label="CNIC (optional)">
                <Input
                  value={form.cnic}
                  onChange={(event) => set('cnic')(event.target.value)}
                />
              </FormField>
              <FormField label="Emergency contact (optional)">
                <Input
                  value={form.emergency_contact}
                  onChange={(event) =>
                    set('emergency_contact')(event.target.value)
                  }
                />
              </FormField>
            </Grid>
          </PageSection>

          <PageSection title="Contact">
            <Stack>
              <Grid>
                <FormField label="Phone">
                  <Input
                    type="tel"
                    value={form.phone}
                    onChange={(event) => set('phone')(event.target.value)}
                  />
                </FormField>
                <FormField label="Email">
                  <Input
                    type="email"
                    value={form.email}
                    onChange={(event) => set('email')(event.target.value)}
                  />
                </FormField>
              </Grid>
              <FormField label="Address (optional)">
                <Textarea
                  rows={2}
                  value={form.address}
                  onChange={(event) => set('address')(event.target.value)}
                />
              </FormField>
            </Stack>
          </PageSection>

          <PageSection title="Employment">
            <Grid>
              <FormField label="Department">
                <Input
                  value={form.department}
                  onChange={(event) => set('department')(event.target.value)}
                />
              </FormField>
              <FormField label="Designation">
                <Input
                  value={form.designation}
                  onChange={(event) => set('designation')(event.target.value)}
                />
              </FormField>
              <DatePicker
                label="Joining date"
                clearable
                value={form.joining_date || null}
                onValueChange={(value) => set('joining_date')(value ?? '')}
              />
              <FormField label="Salary basis">
                <Select
                  value={form.salary_basis}
                  onChange={(event) => set('salary_basis')(event.target.value)}
                >
                  <option value="monthly">Monthly</option>
                </Select>
              </FormField>
            </Grid>
          </PageSection>

          <PageSection title="Bank details">
            <FormField
              label="Bank details (optional)"
              description="Stored locally only; this app never initiates bank transfers."
            >
              <Textarea
                rows={2}
                value={form.bank_details}
                onChange={(event) => set('bank_details')(event.target.value)}
              />
            </FormField>
          </PageSection>

          <Inline>
            <Button
              type="button"
              variant="quiet"
              onClick={onBack}
              disabled={busy}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              variant="primary"
              loading={busy}
              disabled={editingId !== null && !employee}
            >
              {route.kind === 'new' ? 'Add employee' : 'Save changes'}
            </Button>
          </Inline>
        </Stack>
      </form>
    </WorkspacePage>
  )
}
