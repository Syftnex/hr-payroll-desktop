import { useState } from 'react'
import { tableCsvExport } from '../../shared/tableExport'
import {
  Button,
  Checkbox,
  DataTable,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  EmptyState,
  ErrorState,
  FormField,
  Inline,
  Input,
  Label,
  PageSection,
  Stack,
  StatusBadge,
  toast,
} from '@syftnex/ui'
import { api, errorMessage } from '../../services/api'
import type { LeaveCategory } from '../../services/api'
import { FormDialog, useLoad } from '../../shared/ui'
import type { ConfirmState } from '../../shared/ui'

export function LeaveCategories({
  isAdmin,
  setConfirm,
}: {
  isAdmin: boolean
  setConfirm: (state: ConfirmState | null) => void
}) {
  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<LeaveCategory | null>(null)
  const [name, setName] = useState('')
  const [isPaid, setIsPaid] = useState(true)

  const categories = useLoad<{ items: LeaveCategory[] }>(
    () => api('/leave-categories'),
    [],
  )
  const items: LeaveCategory[] = categories.data?.items ?? []

  async function submit() {
    if (!name.trim()) throw new Error('Category name is required.')
    if (editing) {
      await api(`/leave-categories/${editing.id}`, {
        method: 'PUT',
        body: { name: name.trim(), is_paid: isPaid },
      })
      toast.success(`Leave category “${name.trim()}” updated.`)
    } else {
      await api('/leave-categories', {
        method: 'POST',
        body: { name: name.trim(), is_paid: isPaid },
      })
      toast.success(`Leave category “${name.trim()}” added.`)
    }
    categories.reload()
  }

  return (
    <PageSection
      title="Leave categories"
      actions={
        isAdmin ? (
          <Button
            type="button"
            variant="secondary"
            onClick={() => {
              setEditing(null)
              setName('')
              setIsPaid(true)
              setFormOpen(true)
            }}
          >
            Add category
          </Button>
        ) : undefined
      }
    >
      <Stack>
        <DataTable
          variant="listing"
          label="Leave categories"
          onExport={tableCsvExport('leave-categories.csv')}
          data={items}
          getRowId={(category) => String(category.id)}
          loading={categories.loading && !categories.data}
          error={
            categories.error && !categories.data ? (
              <ErrorState>{errorMessage(categories.error)}</ErrorState>
            ) : undefined
          }
          emptyContent={
            <EmptyState>
              No leave categories yet. Add Annual, Casual, Sick and Unpaid to
              get started.
            </EmptyState>
          }
          defaultPagination={{ pageIndex: 0, pageSize: 25 }}
          pageSizeOptions={[10, 25, 50]}
          columns={[
            {
              id: 'name',
              header: 'Name',
              headerLabel: 'Name',
              accessor: (category) => category.name,
              filter: { type: 'text' },
              cell: ({ row: category }) => category.name,
            },
            {
              id: 'paid',
              header: 'Paid',
              headerLabel: 'Paid',
              accessor: (category) => (category.is_paid ? 'paid' : 'unpaid'),
              filter: {
                type: 'multi',
                options: [
                  { value: 'paid', label: 'paid' },
                  { value: 'unpaid', label: 'unpaid' },
                ],
              },
              cell: ({ row: category }) => (
                <StatusBadge tone={category.is_paid ? 'success' : 'warning'}>
                  {category.is_paid ? 'paid' : 'unpaid'}
                </StatusBadge>
              ),
            },
          ]}
          {...(isAdmin
            ? {
                renderRowActions: (category: LeaveCategory) => (
                  <DropdownMenu>
                    <DropdownMenuTrigger
                      type="button"
                      variant="quiet"
                      aria-label={`Actions for ${category.name}`}
                    >
                      Actions
                    </DropdownMenuTrigger>
                    <DropdownMenuContent
                      align="end"
                      label={`Actions for ${category.name}`}
                    >
                      <DropdownMenuItem
                        onSelect={() => {
                          setEditing(category)
                          setName(category.name)
                          setIsPaid(category.is_paid)
                          setFormOpen(true)
                        }}
                      >
                        Edit
                      </DropdownMenuItem>
                      <DropdownMenuSeparator />
                      <DropdownMenuItem
                        destructive
                        onSelect={() =>
                          setConfirm({
                            title: `Delete “${category.name}”?`,
                            body: 'Leave already recorded under this category may prevent deletion. This cannot be undone.',
                            confirmLabel: 'Delete category',
                            danger: true,
                            onConfirm: async () => {
                              await api(`/leave-categories/${category.id}`, {
                                method: 'DELETE',
                              })
                              toast.success(
                                `Leave category “${category.name}” deleted.`,
                              )
                              categories.reload()
                            },
                          })
                        }
                      >
                        Delete
                      </DropdownMenuItem>
                    </DropdownMenuContent>
                  </DropdownMenu>
                ),
              }
            : {})}
        />
      </Stack>
      <FormDialog
        open={formOpen}
        title={editing ? 'Edit leave category' : 'Add leave category'}
        submitLabel={editing ? 'Save changes' : 'Add category'}
        onClose={() => setFormOpen(false)}
        onSubmit={submit}
      >
        <Stack>
          <FormField label="Category name">
            <Input
              required
              value={name}
              placeholder="e.g. Annual, Casual, Sick, Unpaid"
              onChange={(event) => setName(event.target.value)}
            />
          </FormField>
          <Inline>
            <Checkbox
              id="leave-category-paid"
              checked={isPaid}
              onChange={(event) => setIsPaid(event.target.checked)}
            />
            <Label htmlFor="leave-category-paid">
              Paid leave (unpaid leave feeds payroll deductions)
            </Label>
          </Inline>
        </Stack>
      </FormDialog>
    </PageSection>
  )
}
