import { useState } from 'react'
import {
  Alert,
  Button,
  FormField,
  Grid,
  Inline,
  Input,
  PageSection,
  Select,
  Skeleton,
  Stack,
  toast,
} from '@syftnex/ui'
import {
  api,
  errorMessage,
  formatMoney,
  minorToInput,
  parseMoneyToMinor,
} from '../../services/api'
import type {
  Company,
  SalaryComponent,
  SalaryStructure,
} from '../../services/api'

export interface ComponentDraft {
  id: number
  name: string
  kind: 'earning' | 'deduction'
  amount: string
}

export function SalaryEditor({
  company,
  employeeId,
  structure,
  loading,
  loadError,
  onSaved,
}: {
  company: Company
  employeeId: number
  structure: SalaryStructure | null
  loading: boolean
  loadError: unknown
  onSaved: () => void
}) {
  const [basic, setBasic] = useState('')
  const [components, setComponents] = useState<ComponentDraft[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)

  // Populate the editor when the structure loads (adjusting state
  // during render, per React docs, instead of in an effect).
  const [editorFor, setEditorFor] = useState(structure)
  if (structure !== editorFor) {
    setEditorFor(structure)
    if (structure) {
      setBasic(minorToInput(structure.basic_minor))
      setComponents(
        structure.components.map((component, index) => ({
          id: index + 1,
          name: component.name,
          kind: component.kind,
          amount: minorToInput(component.amount_minor),
        })),
      )
    }
  }

  const basicParsed = parseMoneyToMinor(basic)
  const basicMinor = basicParsed ?? 0
  const amountsValid =
    basicParsed !== null &&
    components.every(
      (component) => parseMoneyToMinor(component.amount) !== null,
    )
  const parsedComponents: SalaryComponent[] = components.map((component) => ({
    name: component.name,
    kind: component.kind,
    amount_minor: parseMoneyToMinor(component.amount) ?? 0,
  }))
  const earnings = parsedComponents
    .filter((component) => component.kind === 'earning')
    .reduce((sum, component) => sum + component.amount_minor, 0)
  const deductions = parsedComponents
    .filter((component) => component.kind === 'deduction')
    .reduce((sum, component) => sum + component.amount_minor, 0)
  const gross = basicMinor + earnings
  const net = gross - deductions

  async function handleSave() {
    setError(null)
    if (parseMoneyToMinor(basic) === null || basicMinor < 0) {
      setError(new Error('Enter a valid basic salary amount.'))
      return
    }
    for (const component of components) {
      if (!component.name.trim()) {
        setError(new Error('Every salary component needs a name.'))
        return
      }
      const amount = parseMoneyToMinor(component.amount)
      if (amount === null || amount < 0) {
        setError(
          new Error(`Enter a valid amount for “${component.name.trim()}”.`),
        )
        return
      }
    }
    setBusy(true)
    try {
      await api(`/employees/${employeeId}/salary-structure`, {
        method: 'PUT',
        body: {
          basic_minor: basicMinor,
          components: parsedComponents.map((component) => ({
            ...component,
            name: component.name.trim(),
          })),
        },
      })
      toast.success(
        'Salary structure saved. It applies to future payroll runs.',
      )
      onSaved()
    } catch (caught) {
      setError(caught)
    } finally {
      setBusy(false)
    }
  }

  const shownError = loadError ?? error

  return (
    <PageSection
      title="Salary structure"
      description={`Amounts in ${company.currency}; stored exactly in minor units.`}
    >
      <Stack>
        {shownError ? (
          <Alert tone="error" role="alert">
            {errorMessage(shownError)}
          </Alert>
        ) : null}
        {loading && !structure ? (
          <Stack aria-label="Loading salary">
            <Skeleton />
            <Skeleton />
          </Stack>
        ) : null}
        <Grid>
          <FormField label={`Basic salary (${company.currency})`}>
            <Input
              inputMode="decimal"
              value={basic}
              onChange={(event) => setBasic(event.target.value)}
              placeholder="0.00"
            />
          </FormField>
        </Grid>
        {components.map((component, index) => (
          <Grid key={component.id}>
            <FormField label={`Component ${index + 1} name`}>
              <Input
                value={component.name}
                placeholder="e.g. House rent, Advance recovery"
                onChange={(event) =>
                  setComponents((current) =>
                    current.map((item, itemIndex) =>
                      itemIndex === index
                        ? { ...item, name: event.target.value }
                        : item,
                    ),
                  )
                }
              />
            </FormField>
            <FormField label={`Component ${index + 1} kind`}>
              <Select
                value={component.kind}
                onChange={(event) => {
                  const value = event.target.value
                  if (value !== 'earning' && value !== 'deduction') return
                  setComponents((current) =>
                    current.map((item, itemIndex) =>
                      itemIndex === index ? { ...item, kind: value } : item,
                    ),
                  )
                }}
              >
                <option value="earning">Earning</option>
                <option value="deduction">Deduction</option>
              </Select>
            </FormField>
            <FormField
              label={`Component ${index + 1} amount (${company.currency})`}
            >
              <Input
                inputMode="decimal"
                value={component.amount}
                onChange={(event) =>
                  setComponents((current) =>
                    current.map((item, itemIndex) =>
                      itemIndex === index
                        ? { ...item, amount: event.target.value }
                        : item,
                    ),
                  )
                }
              />
            </FormField>
            <Button
              type="button"
              variant="quiet"
              aria-label={`Remove component ${component.name || index + 1}`}
              onClick={() =>
                setComponents((current) =>
                  current.filter((_, itemIndex) => itemIndex !== index),
                )
              }
            >
              Remove
            </Button>
          </Grid>
        ))}
        <Inline>
          <Button
            type="button"
            variant="secondary"
            onClick={() =>
              setComponents((current) => [
                ...current,
                {
                  id: Math.max(0, ...components.map((entry) => entry.id)) + 1,
                  name: '',
                  kind: 'earning',
                  amount: '',
                },
              ])
            }
          >
            Add component
          </Button>
          <Button
            type="button"
            variant="primary"
            loading={busy}
            onClick={() => void handleSave()}
          >
            Save salary structure
          </Button>
        </Inline>
        <Inline role="group" aria-label="Salary totals preview">
          {amountsValid ? (
            <>
              <span>
                Gross <strong>{formatMoney(gross, company.currency)}</strong>
              </span>
              <span>
                Deductions{' '}
                <strong>{formatMoney(deductions, company.currency)}</strong>
              </span>
              <span>
                Net <strong>{formatMoney(net, company.currency)}</strong>
              </span>
            </>
          ) : (
            <span>Enter valid amounts to preview totals.</span>
          )}
        </Inline>
        <p>
          <small>
            Deductions are configurable/manual amounts. This edition does not
            calculate statutory tax or contributions automatically.
          </small>
        </p>
      </Stack>
    </PageSection>
  )
}
