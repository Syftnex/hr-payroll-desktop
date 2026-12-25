import { useEffect, useRef, useState } from 'react'
import type { FormEvent, ReactElement, ReactNode } from 'react'
import {
  Alert,
  Button,
  Combobox,
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  EmptyState,
  ErrorState,
  FormField,
  Grid as SxGrid,
  Inline as SxInline,
  PageHeader,
  Skeleton,
  Spinner,
  Stack as SxStack,
  StatusBadge as SxStatusBadge,
} from '@syftnex/ui'
import type { BrandingConfig } from '@syftnex/ui'
import { errorMessage } from '../services/api'

/** Layout primitives + toast, re-exported so feature pages have one import. */
export {
  Divider,
  Grid,
  Inline,
  Panel,
  Stack,
  Toolbar,
  toast,
} from '@syftnex/ui'

/**
 * Product + platform identity shared by the app shell and the auth pages
 * (docs/branding-guide.md three layers). The organization layer is the
 * signed-in company, supplied by App.tsx where the company is known.
 */
export const PRODUCT_BRANDING: BrandingConfig = {
  product: {
    name: 'HR Payroll',
    subtitle: 'Free HR Payroll',
    // Final product logo (Ahmad, 2026-12-24): rounded-square Syftnex X
    // + 'HR Payroll', no 'Syftnex' word. Image descriptor per
    // docs/branding-guide.md; dark + compact variants included.
    logo: {
      src: '/logo-hr-payroll.png',
      darkSrc: '/logo-hr-payroll-dark.png',
      compactSrc: '/logo-hr-payroll-icon.png',
      compactDarkSrc: '/logo-hr-payroll-icon.png',
      alt: 'HR Payroll',
      width: 148,
      height: 42,
    },
    compactLogo: {
      src: '/logo-hr-payroll-icon.png',
      alt: 'HR Payroll',
      width: 32,
      height: 32,
    },
    showName: false,
    accessibleLabel: 'HR Payroll',
  },
  platform: { name: 'Syftnex' },
}

export function PageHead({
  title,
  description,
  actions,
}: {
  title: string
  description?: string | undefined
  actions?: ReactNode
}) {
  return (
    <PageHeader title={title} {...(description ? { description } : {})}>
      {actions}
    </PageHeader>
  )
}

export function ErrorAlert({ error }: { error: unknown }) {
  if (!error) return null
  return (
    <Alert tone="error" role="alert">
      {errorMessage(error)}
    </Alert>
  )
}

export function Loading({ label = 'Loading…' }: { label?: string }) {
  return (
    <SxInline role="status">
      <Spinner aria-label={label} /> <span>{label}</span>
    </SxInline>
  )
}

/** Full-page loading placeholder built from Skeleton bars. */
export function PageSkeleton({ label = 'Loading…' }: { label?: string }) {
  return (
    <SxStack role="status" aria-label={label}>
      <Skeleton />
      <SxGrid>
        <Skeleton />
        <Skeleton />
        <Skeleton />
        <Skeleton />
      </SxGrid>
      <Skeleton />
    </SxStack>
  )
}

export function Empty({
  children,
  action,
}: {
  children: ReactNode
  action?: ReactNode
}) {
  return <EmptyState {...(action ? { action } : {})}>{children}</EmptyState>
}

/** Blocking load failure with an optional retry, via ErrorState. */
export function ErrorBlock({
  error,
  onRetry,
}: {
  error: unknown
  onRetry?: () => void
}) {
  if (!error) return null
  return (
    <ErrorState
      {...(onRetry
        ? {
            action: (
              <Button type="button" variant="secondary" onClick={onRetry}>
                Try again
              </Button>
            ),
          }
        : {})}
    >
      {errorMessage(error)}
    </ErrorState>
  )
}

const STATUS_TONES: Record<
  string,
  'neutral' | 'info' | 'success' | 'warning' | 'error'
> = {
  active: 'success',
  approved: 'success',
  finalized: 'success',
  present: 'success',
  pending: 'warning',
  draft: 'warning',
  half_day: 'warning',
  leave: 'info',
  holiday: 'info',
  absent: 'error',
  rejected: 'error',
  archived: 'neutral',
}

/** Status pill for the domain statuses used across feature pages. */
export function StatusBadge({ status }: { status: string }) {
  const label = status.replaceAll('_', ' ')
  return (
    <SxStatusBadge tone={STATUS_TONES[status] ?? 'neutral'}>
      {label.charAt(0).toUpperCase() + label.slice(1)}
    </SxStatusBadge>
  )
}

/** Labelled field wrapping a @syftnex/ui control (Input/Select/Textarea). */
export function Field({
  label,
  description,
  error,
  children,
}: {
  label: string
  description?: string
  error?: string
  children: ReactElement<{
    id?: string
    required?: boolean
    'aria-invalid'?: boolean
    'aria-describedby'?: string
  }>
}) {
  return (
    <FormField
      label={label}
      {...(description ? { description } : {})}
      {...(error ? { error } : {})}
    >
      {children}
    </FormField>
  )
}

export interface ConfirmState {
  title: string
  body: string
  confirmLabel: string
  danger?: boolean
  onConfirm: () => Promise<void> | void
}

export function ConfirmDialog({
  state,
  onClose,
}: {
  state: ConfirmState | null
  onClose: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)

  const [resetFor, setResetFor] = useState(state)
  if (state !== resetFor) {
    setResetFor(state)
    setError(null)
    setBusy(false)
  }

  if (!state) return null

  async function handleConfirm() {
    if (!state) return
    setBusy(true)
    setError(null)
    try {
      await state.onConfirm()
      setBusy(false)
      onClose()
    } catch (caught) {
      setError(caught)
      setBusy(false)
    }
  }

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !busy) onClose()
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{state.title}</DialogTitle>
        </DialogHeader>
        <DialogBody>
          <SxStack>
            <p>{state.body}</p>
            <ErrorAlert error={error} />
          </SxStack>
        </DialogBody>
        <DialogFooter>
          <Button
            type="button"
            variant="quiet"
            onClick={onClose}
            disabled={busy}
          >
            Cancel
          </Button>
          <Button
            type="button"
            variant={state.danger ? 'danger' : 'primary'}
            loading={busy}
            onClick={() => void handleConfirm()}
          >
            {state.confirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Modal form dialog with submit handling and inline API error display. */
export function FormDialog({
  open,
  title,
  submitLabel,
  onClose,
  onSubmit,
  children,
}: {
  open: boolean
  title: string
  submitLabel: string
  onClose: () => void
  onSubmit: () => Promise<void>
  children: ReactNode
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)

  const [wasOpen, setWasOpen] = useState(open)
  if (open !== wasOpen) {
    setWasOpen(open)
    if (open) {
      setError(null)
      setBusy(false)
    }
  }

  if (!open) return null

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await onSubmit()
      setBusy(false)
      onClose()
    } catch (caught) {
      setError(caught)
      setBusy(false)
    }
  }

  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next && !busy) onClose()
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
        </DialogHeader>
        <form onSubmit={(event) => void handleSubmit(event)}>
          <DialogBody>
            <SxStack>
              <ErrorAlert error={error} />
              {children}
            </SxStack>
          </DialogBody>
          <DialogFooter>
            <Button
              type="button"
              variant="quiet"
              onClick={onClose}
              disabled={busy}
            >
              Cancel
            </Button>
            <Button type="submit" variant="primary" loading={busy}>
              {submitLabel}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/**
 * Searchable employee picker (Combobox) shared by Leave and Reports.
 * Value is the employee id as a string; '' means no selection.
 */
export function EmployeeCombobox({
  employees,
  value,
  onChange,
  required,
  clearable,
  placeholder,
  loading,
  disabled,
}: {
  employees: readonly { id: number; name: string; code: string }[]
  value: string
  onChange: (value: string) => void
  required?: boolean
  clearable?: boolean
  placeholder?: string
  loading?: boolean
  disabled?: boolean
}) {
  return (
    <Combobox
      label="Employee"
      options={employees.map((employee) => ({
        value: String(employee.id),
        label: employee.name,
        description: employee.code,
        keywords: [employee.code],
      }))}
      value={value || null}
      onValueChange={(next) => onChange(next ?? '')}
      {...(required ? { required } : {})}
      {...(clearable ? { clearable } : {})}
      {...(placeholder ? { placeholder } : {})}
      {...(loading ? { loading } : {})}
      {...(disabled ? { disabled } : {})}
      noResultsText="No employees match."
    />
  )
}

/** Small async loader hook: runs `load` on mount and whenever the
 * explicit `deps` (the values `load` closes over) change, and exposes
 * reload. Implemented with refs so the effect itself has no dynamic
 * dependency array (react-hooks/exhaustive-deps) and a stale response
 * from a superseded load can never overwrite newer data. */
export function useLoad<T>(
  load: () => Promise<T>,
  deps: readonly unknown[],
): {
  data: T | null
  error: unknown
  loading: boolean
  reload: () => void
} {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [loading, setLoading] = useState(true)
  const [tick, setTick] = useState(0)

  const loadRef = useRef(load)
  useEffect(() => {
    loadRef.current = load
  })
  const runRef = useRef<{
    deps: readonly unknown[]
    tick: number
    token: number
  } | null>(null)

  useEffect(() => {
    const previous = runRef.current
    if (
      previous &&
      previous.tick === tick &&
      previous.deps.length === deps.length &&
      previous.deps.every((dep, index) => Object.is(dep, deps[index]))
    ) {
      return
    }
    const token = (previous?.token ?? 0) + 1
    runRef.current = { deps, tick, token }
    const isCurrent = () => runRef.current?.token === token
    setLoading(true)
    loadRef
      .current()
      .then((result) => {
        if (isCurrent()) {
          setData(result)
          setError(null)
        }
      })
      .catch((caught: unknown) => {
        if (isCurrent()) setError(caught)
      })
      .finally(() => {
        if (isCurrent()) setLoading(false)
      })
    // `deps` is a fresh array each render, so this runs often; the
    // runRef guard above makes repeat runs with unchanged values a
    // no-op, and only a real deps/tick change starts a new load.
  }, [tick, deps])

  return { data, error, loading, reload: () => setTick((value) => value + 1) }
}
