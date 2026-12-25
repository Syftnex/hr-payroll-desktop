import { useRef, useState } from 'react'
import {
  Alert,
  Button,
  FormField,
  Input,
  PageSection,
  Stack,
  SummaryTable,
  Toolbar,
  toast,
} from '@syftnex/ui'
import { api, apiUpload, errorMessage } from '../../services/api'
import type {
  UpdateApplyResult,
  UpdateStatus,
  UpdateVerifyResult,
} from '../../services/api'
import { useLoad } from '../../shared/ui'
import type { ConfirmState } from '../../shared/ui'
import { formatWhen } from './formatWhen'

export function Updates({
  setConfirm,
}: {
  setConfirm: (state: ConfirmState | null) => void
}) {
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [verified, setVerified] = useState<UpdateVerifyResult | null>(null)
  const [verifiedFor, setVerifiedFor] = useState<string | null>(null)
  const [applied, setApplied] = useState<UpdateApplyResult | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  const status = useLoad<UpdateStatus>(() => api('/update/status'), [])
  const fileKey = file ? `${file.name}:${file.size}` : null
  const canApply = Boolean(file && verified && verifiedFor === fileKey)

  async function checkOnline() {
    setBusy('online')
    setError(null)
    try {
      await api('/update/check-online', { method: 'POST' })
      toast.success(
        'Checking for updates… If a new version is available, you will be asked to install it.',
      )
    } catch (caught) {
      setError(caught)
    } finally {
      setBusy(null)
    }
  }

  async function verify() {
    if (!file) {
      setError(new Error('Choose a signed update package (.zip) first.'))
      return
    }
    setBusy('verify')
    setError(null)
    setApplied(null)
    try {
      const form = new FormData()
      form.append('file', file)
      const result = await apiUpload<UpdateVerifyResult>('/update/verify', form)
      setVerified(result)
      setVerifiedFor(fileKey)
      toast.success(`Update package verified: version ${result.version}.`)
    } catch (caught) {
      setVerified(null)
      setVerifiedFor(null)
      setError(caught)
    } finally {
      setBusy(null)
    }
  }

  function askApply() {
    if (!file || !verified) return
    const chosen = file
    setConfirm({
      title: `Apply update to version ${verified.version}?`,
      body: 'The package signature is verified again, a verified safety backup of your data is created first, the update is staged and the database is migrated. If anything fails, your data is preserved and the safety backup remains available. A restart is required afterwards to finish replacing program files.',
      confirmLabel: 'Apply update',
      onConfirm: async () => {
        const form = new FormData()
        form.append('file', chosen)
        form.append('confirm', 'true')
        const result = await apiUpload<UpdateApplyResult>('/update/apply', form)
        setApplied(result)
        toast.success(
          `Update ${result.version} staged. Restart the application to finish.`,
        )
        status.reload()
      },
    })
  }

  const shownError = error ?? status.error

  return (
    <PageSection
      title="Updates"
      description="One-click updates from GitHub Releases, or a manual signed update package. Your data stays on this computer either way."
    >
      <Stack>
        {shownError ? (
          <Alert tone="error" role="alert">
            {errorMessage(shownError)}
          </Alert>
        ) : null}
        {status.data ? (
          <SummaryTable>
            <caption>Update status</caption>
            <tbody>
              <tr>
                <th scope="row">Current version</th>
                <td>{status.data.current_version}</td>
              </tr>
              <tr>
                <th scope="row">Update signing key</th>
                <td>
                  {status.data.public_key_configured
                    ? 'Configured'
                    : 'Not configured'}
                </td>
              </tr>
              <tr>
                <th scope="row">Staged update</th>
                <td>
                  {status.data.staged_version
                    ? `${status.data.staged_version} (staged ${formatWhen(status.data.staged_at)}) — restart to finish`
                    : 'None'}
                </td>
              </tr>
            </tbody>
          </SummaryTable>
        ) : null}
        {status.data && !status.data.public_key_configured ? (
          <Alert tone="warning" role="status">
            No update signing key is configured on this installation, so update
            packages will be refused. Configure the update public key before
            applying updates.
          </Alert>
        ) : null}
        {applied ? (
          <Alert tone="success" role="status">
            <Stack>
              <span>
                <strong>
                  Update {applied.version} staged — restart required.
                </strong>{' '}
                {applied.note}
              </span>
              <span>Staged to: {applied.staged_to}</span>
              <span>Safety backup: {applied.safety_backup}</span>
            </Stack>
          </Alert>
        ) : null}
        <Toolbar aria-label="Online update">
          <Button
            type="button"
            variant="primary"
            loading={busy === 'online'}
            onClick={() => void checkOnline()}
          >
            Check for updates
          </Button>
          <span>
            <small>
              Downloads the signed installer from GitHub Releases and restarts
              the app. Checked automatically on startup too.
            </small>
          </span>
        </Toolbar>
        <Toolbar aria-label="Update package">
          <FormField label="Signed update package (.zip)">
            <Input
              ref={fileRef}
              type="file"
              accept=".zip,application/zip"
              onChange={(event) => {
                setFile(event.target.files?.[0] ?? null)
                setVerified(null)
                setVerifiedFor(null)
                setApplied(null)
              }}
            />
          </FormField>
          <Button
            type="button"
            variant="secondary"
            disabled={!file}
            loading={busy === 'verify'}
            onClick={() => void verify()}
          >
            Verify package
          </Button>
          <Button
            type="button"
            variant="primary"
            disabled={!canApply}
            onClick={askApply}
          >
            Apply update…
          </Button>
        </Toolbar>
        {file && !canApply && !applied ? (
          <p>
            <small>Verify the package before applying it.</small>
          </p>
        ) : null}
        {verified && verifiedFor === fileKey ? (
          <Stack>
            <Alert tone="success" role="status">
              Signature verified for version {verified.version}.{' '}
              {verified.files.length} file(s) in the package.
            </Alert>
            <SummaryTable>
              <caption>Update package manifest</caption>
              <tbody>
                <tr>
                  <th scope="row">Version</th>
                  <td>{verified.version}</td>
                </tr>
                <tr>
                  <th scope="row">Release notes</th>
                  <td>{verified.release_notes ?? '—'}</td>
                </tr>
                <tr>
                  <th scope="row">Files</th>
                  <td>
                    {verified.files.length > 0 ? (
                      <ul>
                        {verified.files.slice(0, 20).map((name) => (
                          <li key={name}>{name}</li>
                        ))}
                        {verified.files.length > 20 ? (
                          <li>
                            …and {verified.files.length - 20} more file(s)
                          </li>
                        ) : null}
                      </ul>
                    ) : (
                      '—'
                    )}
                  </td>
                </tr>
              </tbody>
            </SummaryTable>
          </Stack>
        ) : null}
      </Stack>
    </PageSection>
  )
}
