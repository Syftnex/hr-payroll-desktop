import { useCallback, useState } from 'react'
import { toast } from '@syftnex/ui'
import type { WorkflowStep } from '@syftnex/ui'
import {
  api,
  apiDownload,
  currentMonth,
  formatMoney,
  monthLabel,
  parseMoneyToMinor,
  todayIso,
} from '../../services/api'
import type {
  AttendanceMonthlyItem,
  Company,
  PayrollLine,
  PayrollRun,
} from '../../services/api'
import { useLoad } from '../../shared/ui'
import {
  PAYROLL_STEPS,
  STEP_ATTENDANCE,
  STEP_INPUTS,
  STEP_PREVIEW,
  STEP_FINALIZE,
  STEP_PAYSLIPS,
  STEP_PAID,
} from './payrollSteps'

export function usePayrollProcess({
  company,
  canFinalize,
  canAdjust,
  canRecordPayment,
  initialRunId,
  onBack,
}: {
  company: Company
  canFinalize: boolean
  canAdjust: boolean
  canRecordPayment: boolean
  initialRunId: number | null
  onBack: () => void
}) {
  const [runId, setRunId] = useState<number | null>(initialRunId)
  const [run, setRun] = useState<PayrollRun | null>(null)
  const [runError, setRunError] = useState<unknown>(null)
  const [step, setStep] = useState(
    initialRunId !== null ? STEP_PREVIEW : STEP_ATTENDANCE,
  )
  // Furthest step reached: steps before it are completed and navigable,
  // the furthest step itself stays reachable when revisiting earlier ones.
  const [furthest, setFurthest] = useState(
    initialRunId !== null ? STEP_PREVIEW : STEP_ATTENDANCE,
  )
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<unknown>(null)

  const [month, setMonth] = useState(currentMonth())
  const [divisor, setDivisor] = useState(String(company.unpaid_divisor_days))
  const [warningsAck, setWarningsAck] = useState(false)
  const [finalizeConfirm, setFinalizeConfirm] = useState(false)

  const [oneTimeLineId, setOneTimeLineId] = useState('')
  const [oneTimeDescription, setOneTimeDescription] = useState('')
  const [oneTimeKind, setOneTimeKind] = useState<'earning' | 'deduction'>(
    'earning',
  )
  const [oneTimeAmount, setOneTimeAmount] = useState('')

  const [adjustmentLineId, setAdjustmentLineId] = useState('')
  const [adjustmentDescription, setAdjustmentDescription] = useState('')
  const [adjustmentAmount, setAdjustmentAmount] = useState('')

  const [paidDate, setPaidDate] = useState(todayIso())
  const [paymentReference, setPaymentReference] = useState('')

  const [initialized, setInitialized] = useState(initialRunId === null)
  const [syncedDivisor, setSyncedDivisor] = useState<number | null>(null)

  const refreshRun = useCallback(async (id: number) => {
    const fresh = await api<PayrollRun>(`/payroll/${id}`)
    setRun(fresh)
    setRunError(null)
    return fresh
  }, [])

  const initialLoad = useLoad<PayrollRun | null>(
    () =>
      initialRunId === null
        ? Promise.resolve(null)
        : api<PayrollRun>(`/payroll/${initialRunId}`),
    [initialRunId],
  )
  const runLoading = initialLoad.loading && initialRunId !== null
  const shownRunError = runError ?? initialLoad.error
  const [loadedRun, setLoadedRun] = useState<PayrollRun | null>(null)
  if (initialLoad.data && initialLoad.data !== loadedRun) {
    setLoadedRun(initialLoad.data)
    setRun(initialLoad.data)
  }

  // Opening an existing run lands on the step its status implies, with
  // earlier steps completed/navigable: draft -> Preview, finalized ->
  // Payslips (Paid reachable), all paid -> Paid.
  if (run && !initialized) {
    setInitialized(true)
    if (run.status === 'finalized') {
      const allPaid =
        run.lines.length > 0 &&
        run.lines.every((line) => line.paid_status === 'paid')
      setStep(allPaid ? STEP_PAID : STEP_PAYSLIPS)
      setFurthest(STEP_PAID)
    } else {
      setStep(STEP_PREVIEW)
      setFurthest(STEP_PREVIEW)
    }
  }

  // Keep the divisor field in sync with the run without overwriting an
  // in-progress edit when the run reloads with the same divisor.
  if (run && syncedDivisor !== run.unpaid_divisor_days) {
    setSyncedDivisor(run.unpaid_divisor_days)
    setDivisor(String(run.unpaid_divisor_days))
  }

  const attendanceMonth = run?.month ?? month
  const attendance = useLoad<{
    month: string
    items: AttendanceMonthlyItem[]
  }>(
    () =>
      /^\d{4}-\d{2}$/.test(attendanceMonth)
        ? api(`/attendance/monthly?month=${attendanceMonth}`)
        : Promise.resolve({ month: attendanceMonth, items: [] }),
    [attendanceMonth],
  )

  const isDraft = run?.status === 'draft'
  const isFinalized = run?.status === 'finalized'
  // Finalized runs keep their currency snapshot; never re-denominate.
  const money = (minor: number) =>
    formatMoney(minor, run?.currency ?? company.currency)
  const unpaidLines = run
    ? run.lines.filter((line) => line.paid_status !== 'paid')
    : []

  const steps: WorkflowStep[] = PAYROLL_STEPS.map((entry, index) => ({
    id: entry.id,
    label: entry.label,
    description: entry.description,
    status:
      index === step ? 'current' : index < furthest ? 'completed' : 'pending',
    navigable: index <= furthest && index !== step,
  }))

  function goToStep(next: number) {
    setActionError(null)
    setStep(next)
    setFurthest((current) => Math.max(current, next))
  }

  function parseDivisor(): number {
    const parsed = Number(divisor)
    if (!Number.isInteger(parsed) || parsed < 1 || parsed > 366)
      throw new Error('Unpaid divisor must be a whole number of days (1–366).')
    return parsed
  }

  /** Host validation for every Advance transition (docs/api.md). */
  async function advance() {
    setBusy(true)
    setActionError(null)
    try {
      if (step === STEP_ATTENDANCE) {
        if (!/^\d{4}-\d{2}$/.test(attendanceMonth))
          throw new Error('Select a payroll month.')
        if (attendance.loading)
          throw new Error('Wait for the attendance summary to load.')
        if (attendance.error)
          throw new Error(
            'Attendance could not be loaded. Retry before continuing.',
          )
        goToStep(STEP_INPUTS)
      } else if (step === STEP_INPUTS) {
        const parsedDivisor = parseDivisor()
        if (!run) {
          const created = await api<PayrollRun>('/payroll', {
            method: 'POST',
            body: { month, unpaid_divisor_days: parsedDivisor },
          })
          setInitialized(true)
          setRunId(created.id)
          setRun(created)
          toast.success(
            `Draft payroll for ${monthLabel(month)} created. Review the preview before finalizing.`,
          )
        } else if (isDraft && parsedDivisor !== run.unpaid_divisor_days) {
          await api(`/payroll/${run.id}/recompute`, {
            method: 'POST',
            body: { unpaid_divisor_days: parsedDivisor },
          })
          await refreshRun(run.id)
          toast.success(
            'Draft recomputed from current salary, attendance and leave.',
          )
        }
        goToStep(STEP_PREVIEW)
      } else if (step === STEP_PREVIEW) {
        if (!run) throw new Error('Create the draft before previewing it.')
        if (run.lines.length === 0)
          throw new Error(
            'No employees in this run. Check active employees have salary structures, then recompute from Inputs.',
          )
        if (isDraft && run.outdated)
          throw new Error(
            'Attendance, leave or salary changed after this draft was generated. Recompute the draft and review it before finalizing.',
          )
        if (isDraft && run.warnings.length > 0 && !warningsAck)
          throw new Error(
            'Review the warnings and tick the acknowledgement before finalizing.',
          )
        goToStep(STEP_FINALIZE)
      } else if (step === STEP_FINALIZE) {
        if (!run) throw new Error('Create the draft before finalizing it.')
        if (isDraft) {
          if (!canFinalize)
            throw new Error(
              'Your role does not include finalizing payroll. You can prepare and recompute drafts.',
            )
          if (!finalizeConfirm)
            throw new Error(
              'Tick the confirmation to finalize. A finalized run becomes read-only.',
            )
          await api(`/payroll/${run.id}/finalize`, {
            method: 'POST',
            body: { confirm: true, warnings_acknowledged: warningsAck },
          })
          await refreshRun(run.id)
          toast.success(`Payroll for ${monthLabel(run.month)} finalized.`)
        }
        goToStep(STEP_PAYSLIPS)
        setFurthest(STEP_PAID)
      } else if (step === STEP_PAYSLIPS) {
        if (!isFinalized)
          throw new Error('Finalize the run before issuing payslips.')
        goToStep(STEP_PAID)
      } else if (step === STEP_PAID) {
        if (unpaidLines.length > 0)
          throw new Error(
            `${unpaidLines.length} line(s) are still unpaid. Mark them paid, or go back to the payroll list and finish later.`,
          )
        onBack()
      }
    } catch (caught) {
      setActionError(caught)
    } finally {
      setBusy(false)
    }
  }

  async function recompute() {
    if (!run) return
    setBusy(true)
    setActionError(null)
    try {
      await api(`/payroll/${run.id}/recompute`, {
        method: 'POST',
        body: { unpaid_divisor_days: parseDivisor() },
      })
      setWarningsAck(false)
      await refreshRun(run.id)
      toast.success(
        'Draft recomputed from current salary, attendance and leave.',
      )
    } catch (caught) {
      setActionError(caught)
    } finally {
      setBusy(false)
    }
  }

  async function addOneTime() {
    if (!run) return
    const lineId = Number(oneTimeLineId || run.lines[0]?.id)
    const line = run.lines.find((entry) => entry.id === lineId)
    if (!line) throw new Error('Select an employee.')
    if (!oneTimeDescription.trim()) throw new Error('Enter a description.')
    const amountMinor = parseMoneyToMinor(oneTimeAmount)
    if (amountMinor === null || amountMinor === 0)
      throw new Error('Enter a non-zero amount.')
    await api(`/payroll/${run.id}/lines/${line.id}/one-time`, {
      method: 'POST',
      body: {
        description: oneTimeDescription.trim(),
        kind: oneTimeKind,
        amount_minor: Math.abs(amountMinor),
      },
    })
    setWarningsAck(false)
    toast.success(`One-time ${oneTimeKind} added for ${line.employee_name}.`)
    setOneTimeDescription('')
    setOneTimeAmount('')
    await refreshRun(run.id)
  }

  async function addAdjustment() {
    if (!run) return
    const lineId = Number(adjustmentLineId || run.lines[0]?.id)
    const line = run.lines.find((entry) => entry.id === lineId)
    if (!line) throw new Error('Select an employee.')
    if (!adjustmentDescription.trim()) throw new Error('Enter a description.')
    const amountMinor = parseMoneyToMinor(adjustmentAmount)
    if (amountMinor === null || amountMinor === 0)
      throw new Error('Enter a non-zero amount.')
    await api(`/payroll/${run.id}/adjustments`, {
      method: 'POST',
      body: {
        line_id: line.id,
        description: adjustmentDescription.trim(),
        amount_minor: amountMinor,
      },
    })
    toast.success(
      `Adjustment recorded for ${line.employee_name}. The finalized run itself is unchanged.`,
    )
    setAdjustmentDescription('')
    setAdjustmentAmount('')
    await refreshRun(run.id)
  }

  async function runInline(action: () => Promise<void>) {
    setBusy(true)
    setActionError(null)
    try {
      await action()
    } catch (caught) {
      setActionError(caught)
    } finally {
      setBusy(false)
    }
  }

  async function downloadPayslip(line: PayrollLine) {
    if (!run) return
    setActionError(null)
    try {
      await apiDownload(
        `/payroll/${run.id}/lines/${line.id}/payslip.pdf`,
        `payslip-${line.code}-${run.month}.pdf`,
        'GET',
        undefined,
        `Payslip downloaded for ${line.employee_name}.`,
      )
    } catch (caught) {
      setActionError(caught)
    }
  }

  async function markPayment(line: PayrollLine, status: 'paid' | 'unpaid') {
    if (!run) return
    await api(`/payroll/${run.id}/lines/${line.id}/payment`, {
      method: 'POST',
      body: {
        paid_status: status,
        paid_date: status === 'paid' ? paidDate || todayIso() : null,
        payment_reference:
          status === 'paid' && paymentReference.trim()
            ? paymentReference.trim()
            : null,
      },
    })
    toast.success(`Payment status saved for ${line.employee_name}.`)
    await refreshRun(run.id)
  }

  async function markAllPaid() {
    if (!run) return
    for (const line of unpaidLines) {
      await api(`/payroll/${run.id}/lines/${line.id}/payment`, {
        method: 'POST',
        body: {
          paid_status: 'paid',
          paid_date: paidDate || todayIso(),
          payment_reference: paymentReference.trim()
            ? paymentReference.trim()
            : null,
        },
      })
    }
    toast.success(`All ${unpaidLines.length} line(s) marked paid.`)
    await refreshRun(run.id)
  }

  const adjustmentsByLine = new Map<number, PayrollRun['adjustments']>()
  if (run) {
    for (const adjustment of run.adjustments) {
      const list = adjustmentsByLine.get(adjustment.line_id) ?? []
      list.push(adjustment)
      adjustmentsByLine.set(adjustment.line_id, list)
    }
  }

  const advanceLabel =
    step === STEP_INPUTS && !run
      ? 'Create draft & preview'
      : step === STEP_INPUTS &&
          isDraft &&
          run &&
          Number(divisor) !== run.unpaid_divisor_days
        ? 'Recompute & preview'
        : step === STEP_FINALIZE && isDraft
          ? 'Finalize & continue'
          : step === STEP_PAYSLIPS
            ? 'Continue to Paid'
            : step === STEP_PAID
              ? 'Finish'
              : 'Continue'

  return {
    company,
    canFinalize,
    canAdjust,
    canRecordPayment,
    initialRunId,
    onBack,
    runId,
    setRunId,
    run,
    setRun,
    runError,
    setRunError,
    step,
    setStep,
    furthest,
    setFurthest,
    busy,
    setBusy,
    actionError,
    setActionError,
    month,
    setMonth,
    divisor,
    setDivisor,
    warningsAck,
    setWarningsAck,
    finalizeConfirm,
    setFinalizeConfirm,
    oneTimeLineId,
    setOneTimeLineId,
    oneTimeDescription,
    setOneTimeDescription,
    oneTimeKind,
    setOneTimeKind,
    oneTimeAmount,
    setOneTimeAmount,
    adjustmentLineId,
    setAdjustmentLineId,
    adjustmentDescription,
    setAdjustmentDescription,
    adjustmentAmount,
    setAdjustmentAmount,
    paidDate,
    setPaidDate,
    paymentReference,
    setPaymentReference,
    initialized,
    setInitialized,
    syncedDivisor,
    setSyncedDivisor,
    loadedRun,
    setLoadedRun,
    refreshRun,
    initialLoad,
    runLoading,
    shownRunError,
    attendanceMonth,
    attendance,
    isDraft,
    isFinalized,
    money,
    unpaidLines,
    steps,
    adjustmentsByLine,
    advanceLabel,
    goToStep,
    parseDivisor,
    advance,
    recompute,
    addOneTime,
    addAdjustment,
    runInline,
    downloadPayslip,
    markPayment,
    markAllPaid,
  }
}

export type PayrollProcessState = ReturnType<typeof usePayrollProcess>
