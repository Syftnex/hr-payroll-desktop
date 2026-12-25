import { useState } from 'react'
import { tableCsvExport } from '../../shared/tableExport'
import {
  Alert,
  Avatar,
  Badge,
  Button,
  DataTable,
  Inline,
  PageHeader,
  PermissionDeniedState,
  Select,
  Stack,
} from '@syftnex/ui'
import type { DataTableColumn } from '@syftnex/ui'
import { RefreshCw } from 'lucide-react'
import { ApiError, api, errorMessage } from '../../services/api'
import type { AuditLogEntry, AuditLogList } from '../../services/api'
import { ErrorAlert, useLoad } from '../../shared/ui'

const PAGE_LIMIT = 500

function formatWhen(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toLocaleString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

function humanize(value: string): string {
  const text = value.replaceAll('_', ' ').replaceAll('.', ' · ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

const columns: DataTableColumn<AuditLogEntry>[] = [
  {
    id: 'created_at',
    header: 'Time',
    headerLabel: 'Time',
    size: 165,
    pinned: true,
    accessor: (entry) => entry.created_at,
    cell: ({ row: entry }) => (
      <span title={`${entry.created_at} (UTC)`}>
        {formatWhen(entry.created_at)}
      </span>
    ),
  },
  {
    id: 'actor',
    header: 'Actor',
    headerLabel: 'Actor',
    size: 205,
    accessor: (entry) => entry.actor,
    filter: { type: 'text' },
    cell: ({ row: entry }) => (
      <Inline>
        <Avatar name={entry.actor} aria-hidden="true" />
        <span>
          {entry.actor}
          {entry.actor_role ? (
            <>
              {' '}
              <Badge tone={entry.actor_role === 'admin' ? 'info' : 'neutral'}>
                {entry.actor_role}
              </Badge>
            </>
          ) : null}
        </span>
      </Inline>
    ),
  },
  {
    id: 'action',
    header: 'Action',
    headerLabel: 'Action',
    size: 175,
    accessor: (entry) => entry.action,
    filter: { type: 'text' },
    cell: ({ row: entry }) => (
      <span title={entry.action}>{humanize(entry.action)}</span>
    ),
  },
  {
    id: 'entity',
    header: 'Entity',
    headerLabel: 'Entity',
    size: 150,
    responsivePriority: 'low',
    accessor: (entry) =>
      entry.entity_id
        ? `${entry.entity_type} ${entry.entity_id}`
        : entry.entity_type,
    filter: { type: 'text' },
    cell: ({ row: entry }) => (
      <span>
        {humanize(entry.entity_type)}
        {entry.entity_id ? <small> #{entry.entity_id}</small> : null}
      </span>
    ),
  },
  {
    id: 'summary',
    header: 'Summary',
    headerLabel: 'Summary',
    size: 395,
    accessor: (entry) => entry.summary,
    filter: { type: 'text' },
    // No inline style: the listing DataTable composition keeps cells
    // on one line and scrolls horizontally (docs/api.md), which is
    // the package behaviour for every other listing in the app.
    cell: ({ row: entry }) => <span>{entry.summary}</span>,
  },
]

/**
 * Audit log: append-only record of sign-ins and changes, newest
 * first. Administrators (audit.view_all) see every entry; operators
 * see only their own unless granted the full log. Action/entity/actor
 * filters are server-side; the DataTable search and column filters
 * work over the loaded page.
 */
export function AuditLogPage() {
  const [action, setAction] = useState('all')
  const [entityType, setEntityType] = useState('all')
  const [actor, setActor] = useState('all')
  const [search, setSearch] = useState('')

  const { data, error, loading, reload } = useLoad<AuditLogList>(() => {
    const params = new URLSearchParams({ limit: String(PAGE_LIMIT) })
    if (action !== 'all') params.set('action', action)
    if (entityType !== 'all') params.set('entity_type', entityType)
    if (actor !== 'all') params.set('actor', actor)
    return api<AuditLogList>(`/audit-log?${params.toString()}`)
  }, [action, entityType, actor])

  const denied = error instanceof ApiError && error.status === 403
  const filters = data?.filters
  // Keep a selected filter selectable even if it has no rows in scope.
  const withSelected = (values: string[] | undefined, selected: string) =>
    selected !== 'all' && !(values ?? []).includes(selected)
      ? [...(values ?? []), selected].sort()
      : (values ?? [])

  return (
    <Stack>
      <PageHeader
        title="Audit log"
        description="Sign-ins and changes on this computer, newest first. Times are shown in your local time; the stored timestamp is UTC."
      >
        <Button
          type="button"
          variant="secondary"
          leadingIcon={<RefreshCw size={16} aria-hidden="true" />}
          onClick={reload}
        >
          Refresh
        </Button>
      </PageHeader>

      {denied ? (
        <PermissionDeniedState>
          Your role does not include viewing the audit log. Ask an administrator
          if you need access.
        </PermissionDeniedState>
      ) : (
        <>
          <ErrorAlert error={data ? error : null} />
          {data ? (
            <Alert tone="info" role="status">
              {data.scope === 'all'
                ? `Showing ${data.items.length} of ${data.total} entr${data.total === 1 ? 'y' : 'ies'} for all users.`
                : `Showing your own ${data.items.length} of ${data.total} entr${data.total === 1 ? 'y' : 'ies'}. The full log needs the “View the full audit log” permission.`}
              {data.total > data.items.length
                ? ` Only the latest ${PAGE_LIMIT} matching entries are loaded — narrow the filters to see older ones.`
                : ''}
            </Alert>
          ) : null}
          <DataTable
            variant="listing"
            label="Audit log"
            onExport={tableCsvExport('audit-log.csv')}
            data={data?.items ?? []}
            columns={columns}
            getRowId={(entry) => String(entry.id)}
            enableRowSelection={false}
            loading={loading && !data}
            error={error && !data ? errorMessage(error) : undefined}
            emptyContent={
              search.trim() ||
              action !== 'all' ||
              entityType !== 'all' ||
              actor !== 'all'
                ? 'No audit entries match these filters.'
                : 'No audit entries yet. Sign-ins and changes will appear here.'
            }
            onGlobalFilterChange={setSearch}
            defaultPagination={{ pageIndex: 0, pageSize: 10 }}
            pageSizeOptions={[10, 25, 50]}
            toolbarActions={
              <>
                <Select
                  aria-label="Action"
                  value={action}
                  onChange={(event) => setAction(event.target.value)}
                >
                  <option value="all">All actions</option>
                  {withSelected(filters?.actions, action).map((value) => (
                    <option key={value} value={value}>
                      {humanize(value)}
                    </option>
                  ))}
                </Select>
                <Select
                  aria-label="Entity"
                  value={entityType}
                  onChange={(event) => setEntityType(event.target.value)}
                >
                  <option value="all">All entities</option>
                  {withSelected(filters?.entity_types, entityType).map(
                    (value) => (
                      <option key={value} value={value}>
                        {humanize(value)}
                      </option>
                    ),
                  )}
                </Select>
                <Select
                  aria-label="Actor"
                  value={actor}
                  onChange={(event) => setActor(event.target.value)}
                >
                  <option value="all">All actors</option>
                  {withSelected(filters?.actors, actor).map((value) => (
                    <option key={value} value={value}>
                      {value}
                    </option>
                  ))}
                </Select>
              </>
            }
          />
        </>
      )}
    </Stack>
  )
}
