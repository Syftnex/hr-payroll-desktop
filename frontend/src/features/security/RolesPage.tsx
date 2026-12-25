import { useState } from 'react'
import {
  Alert,
  Button,
  PageHeader,
  PermissionDeniedState,
  PermissionMatrix,
  Stack,
  toast,
} from '@syftnex/ui'
import type { PermissionChange, PermissionEdit } from '@syftnex/ui'
import { RefreshCw } from 'lucide-react'
import { ApiError, api, errorMessage } from '../../services/api'
import type { PermissionMatrixData } from '../../services/api'
import { ErrorAlert, Loading, PageSkeleton, useLoad } from '../../shared/ui'

/**
 * Roles & permissions: the @syftnex/ui PermissionMatrix over the two
 * built-in roles. Every capability maps to a backend authorization
 * check; confirmed changes are stored as role-permission overrides
 * and enforced by the API immediately. Core administrator cells are
 * locked on and escalation/destructive cells are locked off for the
 * operator role (see backend app/services/permissions.py).
 */
export function RolesPage() {
  const load = useLoad<PermissionMatrixData>(
    () => api<PermissionMatrixData>('/roles/permissions'),
    [],
  )
  // A confirmed save returns the fresh matrix; it wins over the
  // loaded one until the next refresh.
  const [savedMatrix, setSavedMatrix] = useState<PermissionMatrixData | null>(
    null,
  )
  const matrix = savedMatrix ?? load.data
  const [draft, setDraft] = useState<readonly PermissionEdit[]>([])
  const [confirmError, setConfirmError] = useState<unknown>(null)
  const error = confirmError ?? load.error
  const loading = load.loading

  async function confirm(changes: readonly PermissionChange[]) {
    try {
      const data = await api<PermissionMatrixData>('/roles/permissions', {
        method: 'PUT',
        body: {
          changes: changes.map((change) => ({
            role_id: change.roleId,
            capability_id: change.capabilityId,
            enabled: change.enabled,
          })),
        },
      })
      setSavedMatrix(data)
      setDraft([])
      setConfirmError(null)
      toast.success(
        data.applied === 1
          ? '1 permission change saved. It applies immediately.'
          : `${data.applied ?? changes.length} permission changes saved. They apply immediately.`,
      )
    } catch (caught) {
      // Keep the draft so the administrator can review and retry.
      setConfirmError(caught)
      toast.error(errorMessage(caught))
    }
  }

  const denied = error instanceof ApiError && error.status === 403

  return (
    <Stack>
      <PageHeader
        title="Roles & permissions"
        description="What each role may do. Changes are stored on this computer, enforced by the backend on every request, and recorded in the audit log."
      >
        <Button
          type="button"
          variant="secondary"
          leadingIcon={<RefreshCw size={16} aria-hidden="true" />}
          onClick={() => {
            setSavedMatrix(null)
            setDraft([])
            setConfirmError(null)
            load.reload()
          }}
        >
          Refresh
        </Button>
      </PageHeader>

      {denied ? (
        <PermissionDeniedState>
          Your role does not include viewing roles &amp; permissions. Ask an
          administrator if you need access.
        </PermissionDeniedState>
      ) : (
        <>
          <ErrorAlert error={matrix ? error : null} />
          {loading && !matrix ? (
            <>
              <Loading label="Loading roles & permissions…" />
              <PageSkeleton label="Loading roles & permissions…" />
            </>
          ) : null}
          {!loading && !matrix && error ? (
            <Alert tone="error" role="alert">
              {errorMessage(error)}
            </Alert>
          ) : null}
          {matrix ? (
            <>
              <Alert tone="info" role="status">
                {matrix.can_edit
                  ? 'Tick or untick a capability, then review and confirm. Locked cells are core administrator permissions that cannot be removed, and user management, role changes, backup restore and updates cannot be granted to the operator role.'
                  : 'You can view what each role may do. Only an administrator can change permissions.'}
              </Alert>
              <PermissionMatrix
                label="Role permissions"
                roles={matrix.roles}
                groups={matrix.groups}
                value={draft}
                onChange={setDraft}
                allowBulk={matrix.can_edit}
                {...(matrix.can_edit
                  ? {
                      onConfirm: (changes: readonly PermissionChange[]) =>
                        void confirm(changes),
                    }
                  : {})}
              />
            </>
          ) : null}
        </>
      )}
    </Stack>
  )
}
