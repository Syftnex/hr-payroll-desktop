import { useState } from 'react'
import { tableCsvExport } from '../../shared/tableExport'
import {
  Button,
  DataTable,
  EmptyState,
  ErrorState,
  PageHeader,
  Stack,
  StatusBadge,
} from '@syftnex/ui'
import {
  api,
  errorMessage,
  formatMoney,
  monthLabel,
  savedViewsKeyFor,
} from '../../services/api'
import type { Company, PayrollRunSummary } from '../../services/api'
import { useLoad } from '../../shared/ui'
import { PayrollProcess } from './PayrollProcess'

export function PayrollPage({
  company,
  canFinalize = false,
  canAdjust = false,
  canRecordPayment = false,
}: {
  company: Company
  /** Role permissions (backend-enforced): finalize / adjust / payment. */
  canFinalize?: boolean
  canAdjust?: boolean
  canRecordPayment?: boolean
}) {
  // null = payroll list; otherwise the full-page step-by-step process.
  const [process, setProcess] = useState<
    { kind: 'new' } | { kind: 'run'; runId: number } | null
  >(null)

  const runs = useLoad<{ items: PayrollRunSummary[] }>(
    () => api('/payroll'),
    [],
  )

  if (process !== null) {
    return (
      <PayrollProcess
        company={company}
        canFinalize={canFinalize}
        canAdjust={canAdjust}
        canRecordPayment={canRecordPayment}
        initialRunId={process.kind === 'run' ? process.runId : null}
        onBack={() => {
          setProcess(null)
          runs.reload()
        }}
      />
    )
  }

  return (
    <Stack>
      <PageHeader
        title="Payroll"
        description="Monthly payroll runs. Drafts can be recomputed; finalized runs are read-only and corrected by adjustment."
      >
        <Button
          type="button"
          variant="primary"
          onClick={() => setProcess({ kind: 'new' })}
        >
          Create payroll run
        </Button>
      </PageHeader>

      <DataTable
        variant="listing"
        label="Payroll runs"
        onExport={tableCsvExport('payroll-runs.csv')}
        savedViewsKey={savedViewsKeyFor('payroll-runs')}
        data={runs.data?.items ?? []}
        getRowId={(run) => String(run.id)}
        loading={runs.loading && !runs.data}
        error={
          runs.error && !runs.data ? (
            <ErrorState>{errorMessage(runs.error)}</ErrorState>
          ) : undefined
        }
        emptyContent={
          <EmptyState>
            No payroll runs yet. Create a run for a month to preview the
            calculation.
          </EmptyState>
        }
        defaultPagination={{ pageIndex: 0, pageSize: 25 }}
        pageSizeOptions={[10, 25, 50]}
        columns={[
          {
            id: 'period',
            header: 'Period',
            headerLabel: 'Period',
            accessor: (run) => monthLabel(run.month),
            filter: { type: 'text' },
            cell: ({ row: run }) => (
              <Button
                type="button"
                variant="quiet"
                onClick={() => setProcess({ kind: 'run', runId: run.id })}
              >
                {monthLabel(run.month)}
              </Button>
            ),
          },
          {
            id: 'status',
            header: 'Status',
            headerLabel: 'Status',
            accessor: (run) => run.status,
            filter: {
              type: 'multi',
              options: [
                { value: 'draft', label: 'draft' },
                { value: 'finalized', label: 'finalized' },
              ],
            },
            cell: ({ row: run }) => (
              <StatusBadge
                tone={run.status === 'finalized' ? 'success' : 'warning'}
              >
                {run.status}
              </StatusBadge>
            ),
          },
          {
            id: 'net',
            header: 'Net payable',
            headerLabel: 'Net payable',
            align: 'end',
            accessor: (run) => run.totals?.net_minor ?? run.net_minor ?? '',
            cell: ({ row: run }) => {
              const net = run.totals?.net_minor ?? run.net_minor
              return net !== undefined
                ? formatMoney(net, run.currency ?? company.currency)
                : '—'
            },
          },
        ]}
        renderRowActions={(run) => (
          <Button
            type="button"
            variant="quiet"
            aria-label={`${run.status === 'draft' ? 'Review' : 'View'} payroll for ${monthLabel(run.month)}`}
            onClick={() => setProcess({ kind: 'run', runId: run.id })}
          >
            {run.status === 'draft' ? 'Review' : 'View'}
          </Button>
        )}
      />
    </Stack>
  )
}
