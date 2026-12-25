import { useRef, useState } from 'react'
import {
  Alert,
  Button,
  FormField,
  Grid,
  Inline,
  Input,
  Label,
  PageSection,
  Stack,
  SummaryTable,
  Switch,
  Toolbar,
  toast,
} from '@syftnex/ui'
import { api, apiDownload, apiUpload, errorMessage } from '../../services/api'
import type {
  BackupConfig,
  BackupStatus,
  ScheduledBackupResult,
} from '../../services/api'
import { useLoad } from '../../shared/ui'
import type { ConfirmState } from '../../shared/ui'
import { formatWhen } from './formatWhen'

export function BackupRestore({
  canCreate,
  canConfig,
  canRestore,
  canExportAll,
  setConfirm,
}: {
  canCreate: boolean
  canConfig: boolean
  canRestore: boolean
  canExportAll: boolean
  setConfirm: (state: ConfirmState | null) => void
}) {
  const isAdmin = canCreate || canConfig || canRestore || canExportAll
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [restoreFile, setRestoreFile] = useState<File | null>(null)
  const [restorePassphrase, setRestorePassphrase] = useState('')
  const [backupPassphrase, setBackupPassphrase] = useState('')
  const [backupPassphraseConfirm, setBackupPassphraseConfirm] = useState('')
  const [intervalDays, setIntervalDays] = useState('7')
  const [destinationDir, setDestinationDir] = useState('')
  const [scheduleEnabled, setScheduleEnabled] = useState(true)
  const fileRef = useRef<HTMLInputElement>(null)

  const status = useLoad<BackupStatus>(() => api('/backup/status'), [])
  const config = useLoad<BackupConfig | null>(
    () =>
      canConfig ? api<BackupConfig>('/backup/config') : Promise.resolve(null),
    [canConfig],
  )

  // Populate the schedule fields when the config loads (adjusting
  // state during render, per React docs, instead of in an effect).
  const [configFor, setConfigFor] = useState(config.data)
  if (config.data !== configFor) {
    setConfigFor(config.data)
    if (config.data) {
      setIntervalDays(String(config.data.interval_days))
      setDestinationDir(config.data.destination_dir ?? '')
      setScheduleEnabled(config.data.enabled)
    }
  }

  function reloadAll() {
    status.reload()
    if (canConfig) config.reload()
  }

  async function saveConfig() {
    const interval = Number(intervalDays)
    if (!Number.isInteger(interval) || interval < 1 || interval > 365) {
      setError(
        new Error('Backup interval must be a whole number of days (1–365).'),
      )
      return
    }
    const destination = destinationDir.trim()
    if (
      destination &&
      !destination.startsWith('/') &&
      !/^[A-Za-z]:[\\/]/.test(destination) &&
      !destination.startsWith('\\\\')
    ) {
      setError(
        new Error(
          'Backup destination must be an absolute folder path, or blank for none.',
        ),
      )
      return
    }
    setBusy('config')
    setError(null)
    try {
      await api<BackupConfig>('/backup/config', {
        method: 'PUT',
        body: {
          interval_days: interval,
          destination_dir: destination || null,
          enabled: scheduleEnabled,
        },
      })
      toast.success('Backup schedule saved.')
      reloadAll()
    } catch (caught) {
      setError(caught)
    } finally {
      setBusy(null)
    }
  }

  async function downloadBackup() {
    const passphrase = backupPassphrase
    if (passphrase && passphrase.length < 8) {
      setError(new Error('Backup passphrase must be at least 8 characters.'))
      return
    }
    if (passphrase && passphrase !== backupPassphraseConfirm) {
      setError(new Error('Backup passphrases do not match.'))
      return
    }
    setBusy('/backup')
    setError(null)
    try {
      const result = await apiDownload(
        '/backup',
        passphrase
          ? 'syftnex-hr-payroll-backup.zip.enc'
          : 'syftnex-hr-payroll-backup.zip',
        'POST',
        passphrase ? { passphrase } : {},
      )
      setBackupPassphrase('')
      setBackupPassphraseConfirm('')
      toast.success(
        `${result.filename} downloaded${passphrase ? ' (encrypted — keep the passphrase separately; it cannot be recovered)' : ''}. Keep a copy away from this computer.${result.savedTo ? ` A copy was also saved to ${result.savedTo}.` : ''}`,
      )
      reloadAll()
    } catch (caught) {
      setError(caught)
    } finally {
      setBusy(null)
    }
  }

  async function downloadExport() {
    setBusy('/export/all.zip')
    setError(null)
    try {
      const result = await apiDownload(
        '/export/all.zip',
        'syftnex-hr-payroll-export.zip',
        'GET',
      )
      toast.success(`${result.filename} downloaded.`)
    } catch (caught) {
      setError(caught)
    } finally {
      setBusy(null)
    }
  }

  async function runScheduledNow() {
    setBusy('scheduled')
    setError(null)
    try {
      const result = await api<ScheduledBackupResult>('/backup/scheduled', {
        method: 'POST',
        body: { force: true },
      })
      if (result.skipped) {
        toast.info('Scheduled backup skipped — a backup is not due yet.')
      } else {
        toast.success(
          `Scheduled backup written${result.saved_to ? ` to ${result.saved_to}` : ' to the destination folder'}.`,
        )
      }
      reloadAll()
    } catch (caught) {
      setError(caught)
    } finally {
      setBusy(null)
    }
  }

  function askRestore() {
    if (!restoreFile) {
      setError(new Error('Choose a backup .zip or .zip.enc file first.'))
      return
    }
    if (restoreFile.name.toLowerCase().endsWith('.enc') && !restorePassphrase) {
      setError(
        new Error(
          'This backup is encrypted — enter its passphrase to restore.',
        ),
      )
      return
    }
    const file = restoreFile
    const passphrase = restorePassphrase
    setConfirm({
      title: 'Restore this backup?',
      body: `“${file.name}” will replace the current company data on this computer. A safety backup of the current data is created first. Corrupted, incompatible or wrong-passphrase files are rejected without changing current data. You may need to sign in again afterwards.`,
      confirmLabel: 'Restore backup',
      danger: true,
      onConfirm: async () => {
        const form = new FormData()
        form.append('file', file)
        form.append('confirm', 'true')
        if (passphrase) form.append('passphrase', passphrase)
        const result = await apiUpload<{ ok: boolean; safety_backup?: string }>(
          '/backup/restore',
          form,
        )
        setRestoreFile(null)
        setRestorePassphrase('')
        if (fileRef.current) fileRef.current.value = ''
        toast.success(
          result.safety_backup
            ? `Backup restored. Safety backup of previous data: ${result.safety_backup}`
            : 'Backup restored.',
        )
        reloadAll()
      },
    })
  }

  const shownError = error ?? status.error ?? config.error
  const backupStatus = status.data

  return (
    <PageSection title="Backup, restore & export">
      <Stack>
        {shownError ? (
          <Alert tone="error" role="alert">
            {errorMessage(shownError)}
          </Alert>
        ) : null}
        {backupStatus?.backup_due ? (
          <Alert tone="warning" role="status">
            <strong>Backup due.</strong>{' '}
            {backupStatus.last_backup_at
              ? `Last backup ${formatWhen(backupStatus.last_backup_at)}${backupStatus.days_since_backup !== null ? ` (${backupStatus.days_since_backup} day(s) ago)` : ''}; due every ${backupStatus.due_after_days} day(s).`
              : 'No backup has been recorded yet.'}{' '}
            {canCreate || canConfig
              ? 'Download a backup below, or run the scheduled backup to the destination folder.'
              : 'Ask an administrator to take a backup.'}
          </Alert>
        ) : backupStatus ? (
          <Alert tone="success" role="status">
            Backup is up to date. Last backup{' '}
            {formatWhen(backupStatus.last_backup_at)}; due every{' '}
            {backupStatus.due_after_days} day(s)
            {backupStatus.scheduled_enabled
              ? ''
              : ' (scheduled prompts are turned off)'}
            .
          </Alert>
        ) : null}
        {backupStatus ? (
          <SummaryTable>
            <caption>Backup status</caption>
            <tbody>
              <tr>
                <th scope="row">Last backup</th>
                <td>{formatWhen(backupStatus.last_backup_at)}</td>
              </tr>
              <tr>
                <th scope="row">Due</th>
                <td>
                  {backupStatus.backup_due
                    ? `Yes — every ${backupStatus.due_after_days} day(s)`
                    : `No — every ${backupStatus.due_after_days} day(s)`}
                </td>
              </tr>
              <tr>
                <th scope="row">Scheduled prompts</th>
                <td>{backupStatus.scheduled_enabled ? 'On' : 'Off'}</td>
              </tr>
              <tr>
                <th scope="row">External destination</th>
                <td>
                  {config.data?.destination_dir ??
                    (backupStatus.destination_configured
                      ? 'Configured'
                      : 'Not configured')}
                </td>
              </tr>
            </tbody>
          </SummaryTable>
        ) : null}
        <p>
          All data lives on this computer. Download a full backup regularly and
          keep a copy on a different drive or removable media. Backup, restore
          and export are never blocked by the edition limits.
        </p>
        {!isAdmin ? (
          <Alert tone="info" role="status">
            You can view backup status. Downloading or restoring a backup,
            changing the schedule and exporting all data need the relevant
            permission (Roles &amp; permissions).
          </Alert>
        ) : (
          <>
            {canConfig ? (
              <PageSection title="Scheduled backup">
                <Stack>
                  <Grid>
                    <FormField
                      label="Backup interval (days)"
                      description="A backup is due this many days after the last one."
                    >
                      <Input
                        inputMode="numeric"
                        value={intervalDays}
                        onChange={(event) =>
                          setIntervalDays(event.target.value)
                        }
                      />
                    </FormField>
                    <FormField
                      label="External destination folder (optional)"
                      description="Absolute path, for example on a removable drive. The folder is created if needed; backups are also copied there. Scheduled copies are not encrypted — the passphrase is never stored."
                    >
                      <Input
                        value={destinationDir}
                        placeholder="e.g. /media/backup/syftnex or E:\SyftnexBackups"
                        autoComplete="off"
                        onChange={(event) =>
                          setDestinationDir(event.target.value)
                        }
                      />
                    </FormField>
                  </Grid>
                  <Inline>
                    <Switch
                      id="backup-schedule-enabled"
                      checked={scheduleEnabled}
                      onChange={(event) =>
                        setScheduleEnabled(event.target.checked)
                      }
                    />
                    <Label htmlFor="backup-schedule-enabled">
                      Prompt when a backup is due
                    </Label>
                  </Inline>
                  <Inline>
                    <Button
                      type="button"
                      variant="secondary"
                      loading={busy === 'config'}
                      onClick={() => void saveConfig()}
                    >
                      Save backup schedule
                    </Button>
                    <Button
                      type="button"
                      variant="secondary"
                      disabled={!config.data?.destination_dir}
                      loading={busy === 'scheduled'}
                      onClick={() => void runScheduledNow()}
                    >
                      Run scheduled backup now
                    </Button>
                  </Inline>
                  {!config.data?.destination_dir ? (
                    <p>
                      <small>
                        Save an external destination folder first to enable
                        scheduled backups.
                      </small>
                    </p>
                  ) : null}
                </Stack>
              </PageSection>
            ) : null}

            {canCreate || canExportAll ? (
              <PageSection title="Download backup">
                <Stack>
                  <Grid>
                    <FormField
                      label="Passphrase (optional)"
                      description="Set a passphrase (at least 8 characters) to download an encrypted .zip.enc backup. Without one you get a plain .zip. The passphrase is never stored and cannot be recovered."
                    >
                      <Input
                        type="password"
                        autoComplete="new-password"
                        value={backupPassphrase}
                        onChange={(event) =>
                          setBackupPassphrase(event.target.value)
                        }
                      />
                    </FormField>
                    <FormField label="Confirm passphrase">
                      <Input
                        type="password"
                        autoComplete="new-password"
                        disabled={!backupPassphrase}
                        value={backupPassphraseConfirm}
                        onChange={(event) =>
                          setBackupPassphraseConfirm(event.target.value)
                        }
                      />
                    </FormField>
                  </Grid>
                  <Inline>
                    {canCreate ? (
                      <Button
                        type="button"
                        variant="primary"
                        loading={busy === '/backup'}
                        onClick={() => void downloadBackup()}
                      >
                        {backupPassphrase
                          ? 'Download encrypted backup'
                          : 'Download full backup'}
                      </Button>
                    ) : null}
                    {canExportAll ? (
                      <Button
                        type="button"
                        variant="secondary"
                        loading={busy === '/export/all.zip'}
                        onClick={() => void downloadExport()}
                      >
                        Export all data (CSV bundle)
                      </Button>
                    ) : null}
                  </Inline>
                </Stack>
              </PageSection>
            ) : null}

            {canRestore ? (
              <PageSection title="Restore">
                <Stack>
                  <Toolbar aria-label="Restore backup">
                    <FormField label="Backup file to restore (.zip or .zip.enc)">
                      <Input
                        ref={fileRef}
                        type="file"
                        accept=".zip,.enc,application/zip"
                        onChange={(event) =>
                          setRestoreFile(event.target.files?.[0] ?? null)
                        }
                      />
                    </FormField>
                    <FormField
                      label="Passphrase (encrypted backups)"
                      description="Only needed for .zip.enc backups."
                    >
                      <Input
                        type="password"
                        autoComplete="off"
                        value={restorePassphrase}
                        onChange={(event) =>
                          setRestorePassphrase(event.target.value)
                        }
                      />
                    </FormField>
                    <Button
                      type="button"
                      variant="danger"
                      disabled={!restoreFile}
                      onClick={askRestore}
                    >
                      Restore…
                    </Button>
                  </Toolbar>
                  <Alert tone="info" role="status">
                    Restore replaces current data only after confirmation, and a
                    safety backup is created first.
                  </Alert>
                </Stack>
              </PageSection>
            ) : null}
          </>
        )}
      </Stack>
    </PageSection>
  )
}
