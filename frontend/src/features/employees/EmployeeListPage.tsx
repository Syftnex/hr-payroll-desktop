import { useRef, useState } from 'react'
import { tableCsvExport } from '../../shared/tableExport'
import {
  Alert,
  Avatar,
  Button,
  DataTable,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Inline,
  Link,
  PageHeader,
  Select,
  Stack,
  StatusBadge,
  toast,
} from '@syftnex/ui'
import { MoreHorizontal, Plus } from 'lucide-react'
import {
  api,
  apiDownload,
  apiUpload,
  errorMessage,
  savedViewsKeyFor,
} from '../../services/api'
import type {
  Company,
  Employee,
  EmployeeList,
  ImportResult,
} from '../../services/api'
import { ConfirmDialog, FormDialog, useLoad } from '../../shared/ui'
import type { ConfirmState } from '../../shared/ui'
import type { EmployeeRoute } from './EmployeeFormPage'
import type { CsvPreview } from './csv'
import { parseCsv } from './csv'
import { EmployeeDetail } from './EmployeeDetail'

export function EmployeeListPage({
  company,
  onRouteChange,
}: {
  company: Company
  onRouteChange: (route: EmployeeRoute) => void
}) {
  // Mirrors the DataTable global filter (client-side) for the empty text.
  const [search, setSearch] = useState('')
  const [department, setDepartment] = useState('all')
  const [status, setStatus] = useState<'active' | 'archived' | 'all'>('active')
  const [detailId, setDetailId] = useState<number | null>(null)
  const [confirm, setConfirm] = useState<ConfirmState | null>(null)
  const [actionError, setActionError] = useState<unknown>(null)
  const [importResult, setImportResult] = useState<ImportResult | null>(null)
  const [importPreview, setImportPreview] = useState<CsvPreview | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  // All employees are loaded once; search, department and status are
  // client-side filters over the loaded rows.
  const { data, error, loading, reload } = useLoad<EmployeeList>(
    () => api<EmployeeList>('/employees?status=all'),
    [],
  )

  const departments = [
    ...new Set(
      (data?.items ?? [])
        .map((employee) => employee.department)
        .filter((value): value is string => Boolean(value)),
    ),
  ].sort()
  if (department !== 'all' && !departments.includes(department)) {
    departments.push(department)
  }
  // Quick filters gate the rows handed to DataTable, so the default
  // active-only view carries no active-filter chip or Filters count;
  // archived rows stay reachable through the Status quick filter (and
  // through Filters once All statuses is chosen).
  const visibleEmployees = (data?.items ?? []).filter(
    (employee) =>
      (status === 'all' || employee.status === status) &&
      (department === 'all' || employee.department === department),
  )
  // Load errors with no rows are shown by the DataTable error state; an
  // error over stale rows (or an action error) is shown as an alert.
  const alertError = data ? (error ?? actionError) : actionError

  function openAdd() {
    onRouteChange({ kind: 'new' })
  }

  function openEdit(employee: Employee) {
    onRouteChange({ kind: 'edit', id: employee.id, name: employee.name })
  }

  function askArchive(employee: Employee) {
    setConfirm({
      title: `Archive ${employee.name}?`,
      body: 'Archived employees no longer count toward the active limit. Their attendance, leave, payroll and payslip history is kept and stays viewable.',
      confirmLabel: 'Archive employee',
      onConfirm: async () => {
        await api(`/employees/${employee.id}/archive`, { method: 'POST' })
        toast.success(`${employee.name} archived.`)
        reload()
      },
    })
  }

  function askRestore(employee: Employee) {
    setConfirm({
      title: `Restore ${employee.name}?`,
      body: 'The employee becomes active again and counts toward the active employee limit of this edition.',
      confirmLabel: 'Restore employee',
      onConfirm: async () => {
        await api(`/employees/${employee.id}/restore`, { method: 'POST' })
        toast.success(`${employee.name} restored as active.`)
        reload()
      },
    })
  }

  async function handleExport() {
    setActionError(null)
    try {
      await apiDownload('/employees/export.csv', 'employees.csv')
    } catch (caught) {
      setActionError(caught)
    }
  }

  /** Parse the chosen CSV locally and preview it before importing. */
  async function previewImport(file: File) {
    setActionError(null)
    setImportResult(null)
    if (file.size > 2_000_000) {
      setActionError(new Error('CSV file is too large (max 2 MB).'))
      return
    }
    try {
      const parsed = parseCsv(await file.text())
      const headers = parsed[0]?.map((header) => header.trim()) ?? []
      if (headers.length === 0 || headers.every((header) => !header)) {
        setActionError(
          new Error(
            'That CSV has no header row. Expected columns such as code, name, phone, email, joining_date, department and designation.',
          ),
        )
        return
      }
      setImportPreview({
        file,
        headers,
        rows: parsed.slice(1).map((cells, index) => ({
          id: String(index + 2),
          cells,
        })),
      })
    } catch {
      setActionError(new Error('Could not read that CSV file.'))
    }
  }

  async function handleImport() {
    if (!importPreview) return
    const formData = new FormData()
    formData.append('file', importPreview.file)
    const result = await apiUpload<ImportResult>('/employees/import', formData)
    setImportResult(result)
    toast.success(
      `Import finished: ${result.imported} employee(s) imported, ${result.errors.length} row(s) rejected.`,
    )
    reload()
  }

  return (
    <Stack>
      <PageHeader title="Employees">
        <Button
          type="button"
          variant="secondary"
          onClick={() => fileRef.current?.click()}
        >
          Import CSV
        </Button>
        <input
          ref={fileRef}
          type="file"
          accept=".csv,text/csv"
          hidden
          aria-label="Import employees CSV file"
          onChange={(event) => {
            const file = event.target.files?.[0]
            event.target.value = ''
            if (file) void previewImport(file)
          }}
        />
        <Button
          type="button"
          variant="primary"
          leadingIcon={<Plus aria-hidden="true" />}
          onClick={openAdd}
        >
          Add employee
        </Button>
      </PageHeader>

      {alertError ? (
        <Alert tone="error" role="alert">
          {errorMessage(alertError)}
        </Alert>
      ) : null}
      {importResult && importResult.errors.length > 0 ? (
        <Alert tone="warning" role="status">
          <strong>Rows that were not imported:</strong>
          <ul>
            {importResult.errors.map((rowError) => (
              <li key={`${rowError.row}-${rowError.error}`}>
                Row {rowError.row}: {rowError.error}
              </li>
            ))}
          </ul>
        </Alert>
      ) : null}

      <DataTable
        variant="listing"
        label="Employees"
        savedViewsKey={savedViewsKeyFor('employees')}
        data={visibleEmployees}
        getRowId={(employee) => String(employee.id)}
        loading={loading && !data}
        error={error && !data ? errorMessage(error) : undefined}
        emptyContent={
          search.trim()
            ? `No employees match “${search.trim()}”.`
            : department !== 'all'
              ? `No employees in ${department}.`
              : status === 'archived'
                ? 'No archived employees.'
                : 'No employees yet. Add the first employee to get started.'
        }
        enableRowSelection
        onExport={() => void handleExport()}
        onGlobalFilterChange={setSearch}
        defaultPagination={{ pageIndex: 0, pageSize: 10 }}
        pageSizeOptions={[10, 25, 50]}
        toolbarActions={
          <>
            <Select
              aria-label="Status"
              value={status}
              onChange={(event) => {
                const value = event.target.value
                if (
                  value === 'active' ||
                  value === 'archived' ||
                  value === 'all'
                ) {
                  setStatus(value)
                }
              }}
            >
              <option value="active">Active</option>
              <option value="archived">Archived</option>
              <option value="all">All statuses</option>
            </Select>
            <Select
              aria-label="Department"
              value={department}
              onChange={(event) => setDepartment(event.target.value)}
            >
              <option value="all">All departments</option>
              {departments.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </Select>
          </>
        }
        columns={[
          {
            id: 'employee',
            size: 260,
            header: 'Employee',
            headerLabel: 'Employee',
            accessor: (employee) => employee.name,
            filter: { type: 'text' },
            cell: ({ row: employee }) => (
              <Inline>
                <Avatar name={employee.name} />
                <Link
                  href={`#employee-${employee.id}`}
                  onClick={(event) => {
                    event.preventDefault()
                    setDetailId(employee.id)
                  }}
                >
                  {employee.name}
                </Link>
              </Inline>
            ),
          },
          {
            id: 'id',
            size: 130,
            header: 'ID',
            headerLabel: 'ID',
            accessor: (employee) => employee.code,
            filter: { type: 'text' },
          },
          {
            id: 'department',
            size: 180,
            header: 'Department',
            headerLabel: 'Department',
            accessor: (employee) => employee.department ?? '',
            filter: {
              type: 'multi',
              options: departments.map((value) => ({
                value,
                label: value,
              })),
            },
            cell: ({ row: employee }) => employee.department ?? '—',
          },
          {
            id: 'job-title',
            size: 200,
            header: 'Job title',
            headerLabel: 'Job title',
            accessor: (employee) => employee.designation ?? '',
            filter: { type: 'text' },
            cell: ({ row: employee }) => employee.designation ?? '—',
          },
          {
            id: 'joined',
            size: 130,
            header: 'Joined',
            headerLabel: 'Joined',
            accessor: (employee) => employee.joining_date ?? '',
            filter: { type: 'date' },
            cell: ({ row: employee }) => employee.joining_date ?? '—',
          },
          {
            id: 'status',
            size: 130,
            header: 'Status',
            headerLabel: 'Status',
            accessor: (employee) => employee.status,
            filter: {
              type: 'multi',
              options: [
                { value: 'active', label: 'Active' },
                { value: 'archived', label: 'Archived' },
              ],
            },
            cell: ({ row: employee }) => (
              <StatusBadge
                tone={employee.status === 'active' ? 'success' : 'neutral'}
              >
                {employee.status === 'active' ? 'Active' : 'Archived'}
              </StatusBadge>
            ),
          },
        ]}
        renderRowActions={(employee) => (
          <DropdownMenu>
            <DropdownMenuTrigger
              type="button"
              variant="quiet"
              aria-label={`Actions for ${employee.name}`}
            >
              <MoreHorizontal aria-hidden="true" />
            </DropdownMenuTrigger>
            <DropdownMenuContent
              align="end"
              label={`Actions for ${employee.name}`}
            >
              <DropdownMenuItem onSelect={() => setDetailId(employee.id)}>
                View
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => openEdit(employee)}>
                Edit
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => setDetailId(employee.id)}>
                Salary
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              {employee.status === 'active' ? (
                <DropdownMenuItem onSelect={() => askArchive(employee)}>
                  Archive
                </DropdownMenuItem>
              ) : (
                <DropdownMenuItem onSelect={() => askRestore(employee)}>
                  Restore
                </DropdownMenuItem>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      />

      {detailId !== null ? (
        <EmployeeDetail
          company={company}
          employeeId={detailId}
          onBack={() => {
            setDetailId(null)
            reload()
          }}
          onEdit={(employee) => {
            setDetailId(null)
            openEdit(employee)
          }}
        />
      ) : null}
      <FormDialog
        open={importPreview !== null}
        title={
          importPreview
            ? `Preview import — ${importPreview.file.name}`
            : 'Preview import'
        }
        submitLabel={
          importPreview
            ? `Import ${importPreview.rows.length} row(s)`
            : 'Import'
        }
        onClose={() => setImportPreview(null)}
        onSubmit={handleImport}
      >
        {importPreview ? (
          <Stack>
            <p>
              <small>
                Check the columns and values below — nothing is imported until
                you confirm. Expected columns: code, name, phone, email,
                joining_date, department, designation, status, salary_basis,
                cnic, address, bank_details, emergency_contact. Rows the server
                rejects are reported after import; valid rows are still
                imported.
              </small>
            </p>
            {!importPreview.headers.includes('name') ? (
              <Alert tone="warning" role="status">
                No exact “name” column found — the import requires a header
                named name (lowercase), so this file will be rejected. Rename
                the column and choose the file again.
              </Alert>
            ) : null}
            <DataTable
              variant="listing"
              label="CSV import preview"
              onExport={tableCsvExport('employee-import-preview.csv')}
              data={importPreview.rows}
              getRowId={(row) => row.id}
              emptyContent="The file has a header row but no employee rows."
              defaultPagination={{ pageIndex: 0, pageSize: 10 }}
              pageSizeOptions={[10, 25, 50]}
              columns={[
                {
                  id: 'row',
                  header: 'Row',
                  headerLabel: 'Row',
                  accessor: (row: CsvPreview['rows'][number]) => row.id,
                  cell: ({ row }: { row: CsvPreview['rows'][number] }) =>
                    row.id,
                },
                ...importPreview.headers.map((header, columnIndex) => ({
                  id: `column-${columnIndex}`,
                  header: header || `Column ${columnIndex + 1}`,
                  headerLabel: header || `Column ${columnIndex + 1}`,
                  accessor: (row: CsvPreview['rows'][number]) =>
                    row.cells[columnIndex] ?? '',
                  cell: ({ row }: { row: CsvPreview['rows'][number] }) =>
                    row.cells[columnIndex] ?? '',
                })),
              ]}
            />
          </Stack>
        ) : null}
      </FormDialog>
      <ConfirmDialog state={confirm} onClose={() => setConfirm(null)} />
    </Stack>
  )
}
