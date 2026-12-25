import { useEffect, useRef, useState } from 'react'
import {
  Alert,
  Button,
  FormField,
  Inline,
  Input,
  OrganizationLogo,
  PageSection,
  Stack,
  Toolbar,
  toast,
} from '@syftnex/ui'
import { api, apiBlob, apiUpload, errorMessage } from '../../services/api'
import type { Company } from '../../services/api'
import type { ConfirmState } from '../../shared/ui'

export function CompanyLogo({
  company,
  isAdmin,
  setConfirm,
  onCompanyChange,
}: {
  company: Company
  isAdmin: boolean
  setConfirm: (state: ConfirmState | null) => void
  onCompanyChange: (company: Company) => void
}) {
  const [logoUrl, setLogoUrl] = useState<string | null>(null)
  const [logoError, setLogoError] = useState<unknown>(null)
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [logoVersion, setLogoVersion] = useState(0)
  const fileRef = useRef<HTMLInputElement>(null)
  const hasLogo = Boolean(company.has_logo)

  // The logo endpoint is authenticated, so fetch it as a blob and
  // preview via an object URL instead of a plain image source.
  useEffect(() => {
    if (!hasLogo) return
    let cancelled = false
    let objectUrl: string | null = null
    apiBlob('/company/logo')
      .then((blob) => {
        if (cancelled) return
        objectUrl = URL.createObjectURL(blob)
        setLogoUrl(objectUrl)
        setLogoError(null)
      })
      .catch((caught: unknown) => {
        if (!cancelled) setLogoError(caught)
      })
    return () => {
      cancelled = true
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [hasLogo, company.logo_url, logoVersion])

  async function upload() {
    if (!file) {
      setLogoError(new Error('Choose a PNG or JPEG logo file first.'))
      return
    }
    if (file.size > 2_000_000) {
      setLogoError(new Error('Logo must be at most 2 MB.'))
      return
    }
    setBusy('upload')
    setLogoError(null)
    try {
      const form = new FormData()
      form.append('file', file)
      const saved = await apiUpload<Company>('/company/logo', form)
      onCompanyChange(saved)
      setLogoVersion((value) => value + 1)
      setFile(null)
      if (fileRef.current) fileRef.current.value = ''
      toast.success(
        'Company logo saved. It appears on payslips and in backups.',
      )
    } catch (caught) {
      setLogoError(caught)
    } finally {
      setBusy(null)
    }
  }

  function askRemove() {
    setConfirm({
      title: 'Remove company logo?',
      body: 'The logo will no longer appear on payslips. Existing backups keep the copy they already contain.',
      confirmLabel: 'Remove logo',
      danger: true,
      onConfirm: async () => {
        const saved = await api<Company>('/company/logo', {
          method: 'DELETE',
        })
        onCompanyChange(saved)
        setLogoVersion((value) => value + 1)
        toast.success('Company logo removed.')
      },
    })
  }

  return (
    <PageSection title="Company logo">
      <Stack>
        {logoError ? (
          <Alert tone="error" role="alert">
            {errorMessage(logoError)}
          </Alert>
        ) : null}
        <Inline>
          {hasLogo && logoUrl ? (
            <OrganizationLogo
              organization={{
                name: company.name,
                logo: { src: logoUrl, alt: `${company.name} logo` },
                accessibleLabel: `${company.name} logo`,
              }}
              size={96}
            />
          ) : (
            <OrganizationLogo organization={{ name: company.name }} size={96} />
          )}
          <Stack>
            <span>
              {hasLogo
                ? 'Current logo — shown on payslip PDFs and included in backups.'
                : 'No logo yet. A PNG or JPEG up to 2 MB can be shown on payslip PDFs and is included in backups.'}
            </span>
            {!isAdmin ? (
              <small>
                Operators can view the logo; an administrator can upload or
                remove it.
              </small>
            ) : null}
          </Stack>
        </Inline>
        {isAdmin ? (
          <Toolbar aria-label="Company logo">
            <FormField label="Logo file (PNG or JPEG, up to 2 MB)">
              <Input
                ref={fileRef}
                type="file"
                accept=".png,.jpg,.jpeg,image/png,image/jpeg"
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              />
            </FormField>
            <Button
              type="button"
              variant="primary"
              disabled={!file}
              loading={busy === 'upload'}
              onClick={() => void upload()}
            >
              {hasLogo ? 'Replace logo' : 'Upload logo'}
            </Button>
            {hasLogo ? (
              <Button type="button" variant="danger" onClick={askRemove}>
                Remove logo
              </Button>
            ) : null}
          </Toolbar>
        ) : null}
      </Stack>
    </PageSection>
  )
}
