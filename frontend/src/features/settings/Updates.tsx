import { useState } from 'react'
import { Alert, Button, PageSection, Stack, toast } from '@syftnex/ui'
import { api, errorMessage } from '../../services/api'
import type { UpdateStatus } from '../../services/api'
import { useLoad } from '../../shared/ui'

export function Updates() {
  const [error, setError] = useState<unknown>(null)
  const [checking, setChecking] = useState(false)
  const status = useLoad<UpdateStatus>(() => api('/update/status'), [])

  async function checkForUpdates() {
    setChecking(true)
    setError(null)
    try {
      await api('/update/check-online', { method: 'POST' })
      toast.success(
        'Checking for updates… If a new version is available, you will be asked to install it.',
      )
    } catch (caught) {
      setError(caught)
    } finally {
      setChecking(false)
    }
  }

  const shownError = error ?? status.error

  return (
    <PageSection
      title="Updates"
      description="Keep HR Payroll up to date. Your data stays on this computer."
    >
      <Stack>
        {shownError ? (
          <Alert tone="error" role="alert">
            {errorMessage(shownError)}
          </Alert>
        ) : null}
        {status.data ? (
          <p>
            You are using{' '}
            <strong>HR Payroll {status.data.current_version}</strong>.
            {status.data.staged_version
              ? ` Version ${status.data.staged_version} is ready — restart the app to finish updating.`
              : ' Updates are also checked automatically when the app starts.'}
          </p>
        ) : null}
        <div>
          <Button
            type="button"
            variant="primary"
            loading={checking}
            onClick={() => void checkForUpdates()}
          >
            Check for updates
          </Button>
        </div>
      </Stack>
    </PageSection>
  )
}
