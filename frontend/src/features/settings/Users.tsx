import { useState } from 'react'
import { tableCsvExport } from '../../shared/tableExport'
import {
  Button,
  DataTable,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  EmptyState,
  ErrorState,
  FormField,
  Grid,
  Input,
  PageSection,
  Select,
  Stack,
  StatusBadge,
  toast,
} from '@syftnex/ui'
import { api, errorMessage } from '../../services/api'
import type { User, UserRole } from '../../services/api'
import { FormDialog, useLoad } from '../../shared/ui'
import type { ConfirmState } from '../../shared/ui'

export function Users({
  currentUser,
  setConfirm,
  onLogout,
}: {
  currentUser: User
  setConfirm: (state: ConfirmState | null) => void
  onLogout: () => void
}) {
  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<User | null>(null)
  const [username, setUsername] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [password, setPassword] = useState('')
  const [role, setRole] = useState<UserRole>('operator')

  const users = useLoad<{ items: User[] }>(() => api('/users'), [])
  const items = users.data?.items ?? []
  const adminCount = items.filter((item) => item.role === 'admin').length

  function openAdd() {
    setEditing(null)
    setUsername('')
    setDisplayName('')
    setPassword('')
    setRole('operator')
    setFormOpen(true)
  }

  function openEdit(target: User) {
    setEditing(target)
    setUsername(target.username)
    setDisplayName(target.display_name)
    setPassword('')
    setRole(target.role)
    setFormOpen(true)
  }

  async function submit() {
    if (!displayName.trim()) throw new Error('Display name is required.')
    if (editing) {
      if (password && password.length < 8)
        throw new Error('New password must be at least 8 characters.')
      const roleChanged = role !== editing.role
      await api(`/users/${editing.id}`, {
        method: 'PUT',
        body: {
          display_name: displayName.trim(),
          role,
          ...(password ? { password } : {}),
        },
      })
      setPassword('')
      toast.success(`User “${editing.username}” updated.`)
      users.reload()
      if (editing.id === currentUser.id && (roleChanged || password)) {
        // Role/password changes revoke sessions, including this one.
        toast.info('Your sessions were revoked. Sign in again to continue.')
        onLogout()
      }
    } else {
      if (!username.trim()) throw new Error('Username is required.')
      if (password.length < 8)
        throw new Error('Password must be at least 8 characters.')
      await api('/users', {
        method: 'POST',
        body: {
          username: username.trim(),
          display_name: displayName.trim(),
          password,
          role,
        },
      })
      setPassword('')
      toast.success(
        `User “${username.trim()}” created as ${role}. Share the password with them directly; it is not stored anywhere readable.`,
      )
      users.reload()
    }
  }

  const editingSoleAdmin =
    editing !== null && editing.role === 'admin' && adminCount <= 1

  return (
    <PageSection
      title="Users"
      description="Administrators manage company settings, users, backup, updates and payroll finalization. Operators prepare employees, attendance, leave and draft payroll, and view reports and backup status."
      actions={
        <Button type="button" variant="secondary" onClick={openAdd}>
          Add user
        </Button>
      }
    >
      <Stack>
        <DataTable
          variant="listing"
          label="Users"
          onExport={tableCsvExport('users.csv')}
          data={items}
          getRowId={(target) => String(target.id)}
          loading={users.loading && !users.data}
          error={
            users.error && !users.data ? (
              <ErrorState>{errorMessage(users.error)}</ErrorState>
            ) : undefined
          }
          emptyContent={<EmptyState>No users found.</EmptyState>}
          defaultPagination={{ pageIndex: 0, pageSize: 25 }}
          pageSizeOptions={[10, 25, 50]}
          columns={[
            {
              id: 'username',
              header: 'Username',
              headerLabel: 'Username',
              accessor: (target) => target.username,
              filter: { type: 'text' },
              cell: ({ row: target }) => (
                <span>
                  {target.username}
                  {target.id === currentUser.id ? ' (you)' : ''}
                </span>
              ),
            },
            {
              id: 'display-name',
              header: 'Display name',
              headerLabel: 'Display name',
              accessor: (target) => target.display_name,
              filter: { type: 'text' },
              cell: ({ row: target }) => target.display_name,
            },
            {
              id: 'role',
              header: 'Role',
              headerLabel: 'Role',
              accessor: (target) => target.role,
              filter: {
                type: 'multi',
                options: [
                  { value: 'admin', label: 'admin' },
                  { value: 'operator', label: 'operator' },
                ],
              },
              cell: ({ row: target }) => (
                <StatusBadge
                  tone={target.role === 'admin' ? 'info' : 'neutral'}
                >
                  {target.role}
                </StatusBadge>
              ),
            },
          ]}
          renderRowActions={(target) => (
            <DropdownMenu>
              <DropdownMenuTrigger
                type="button"
                variant="quiet"
                aria-label={`Actions for ${target.username}`}
              >
                Actions
              </DropdownMenuTrigger>
              <DropdownMenuContent
                align="end"
                label={`Actions for ${target.username}`}
              >
                <DropdownMenuItem onSelect={() => openEdit(target)}>
                  Edit
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem
                  destructive
                  disabled={
                    target.id === currentUser.id ||
                    (target.role === 'admin' && adminCount <= 1)
                  }
                  onSelect={() =>
                    setConfirm({
                      title: `Delete user “${target.username}”?`,
                      body: 'This account will no longer be able to sign in, and its sessions are revoked. Company data and history are not deleted.',
                      confirmLabel: 'Delete user',
                      danger: true,
                      onConfirm: async () => {
                        await api(`/users/${target.id}`, {
                          method: 'DELETE',
                        })
                        toast.success(`User “${target.username}” deleted.`)
                        users.reload()
                      },
                    })
                  }
                >
                  Delete
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          )}
        />
        <p>
          <small>
            You cannot delete your own account, and the last administrator
            cannot be demoted or deleted. Changing a role or password revokes
            that user&apos;s sessions.
          </small>
        </p>
      </Stack>
      <FormDialog
        open={formOpen}
        title={editing ? `Edit user — ${editing.username}` : 'Add user'}
        submitLabel={editing ? 'Save changes' : 'Create user'}
        onClose={() => setFormOpen(false)}
        onSubmit={submit}
      >
        <Stack>
          <Grid>
            <FormField
              label="Username"
              {...(editing
                ? { description: 'Usernames cannot be changed.' }
                : {})}
            >
              <Input
                required
                autoComplete="off"
                disabled={editing !== null}
                value={username}
                onChange={(event) => setUsername(event.target.value)}
              />
            </FormField>
            <FormField label="Display name">
              <Input
                required
                value={displayName}
                onChange={(event) => setDisplayName(event.target.value)}
              />
            </FormField>
            <FormField
              label="Role"
              description={
                editingSoleAdmin
                  ? 'This is the last administrator and cannot be demoted.'
                  : role === 'admin'
                    ? 'Full access, including settings, users, backup, updates and payroll finalization.'
                    : 'Prepares employees, attendance, leave and draft payroll; cannot change configuration, back up, or finalize payroll.'
              }
            >
              <Select
                value={role}
                disabled={editingSoleAdmin}
                onChange={(event) => {
                  const value = event.target.value
                  if (value === 'admin' || value === 'operator') {
                    setRole(value)
                  }
                }}
              >
                <option value="operator">Operator</option>
                <option value="admin">Administrator</option>
              </Select>
            </FormField>
            <FormField
              label={editing ? 'New password (optional)' : 'Password'}
              description={
                editing
                  ? 'Leave blank to keep the current password. Setting one revokes this user’s sessions.'
                  : 'At least 8 characters.'
              }
            >
              <Input
                required={!editing}
                type="password"
                autoComplete="new-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
            </FormField>
          </Grid>
        </Stack>
      </FormDialog>
    </PageSection>
  )
}
