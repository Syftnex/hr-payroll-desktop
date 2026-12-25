import { useState } from 'react'
import {
  Button,
  Inline,
  PageHeader,
  PageSection,
  Stack,
  Tab,
  TabList,
  TabPanel,
  Tabs,
  toast,
} from '@syftnex/ui'
import { hasPermission } from '../../services/api'
import type { Company, User } from '../../services/api'
import type { AppShellVariant } from '@syftnex/ui'
import { ConfirmDialog } from '../../shared/ui'
import type { ConfirmState } from '../../shared/ui'
import { Appearance } from './Appearance'
import { CompanyForm } from './CompanyForm'
import { LeaveCategories } from './LeaveCategories'
import { Holidays } from './Holidays'
import { CompanyLogo } from './CompanyLogo'
import { Users } from './Users'
import { BackupRestore } from './BackupRestore'
import { Updates } from './Updates'
import { EditionInfo } from './EditionInfo'

export function SettingsPage({
  company,
  user,
  shellVariant,
  onShellVariantChange,
  onCompanyChange,
  onLogout,
}: {
  company: Company
  user: User
  /** Same value as the AppShell variant; host persists it (App.tsx). */
  shellVariant: AppShellVariant
  onShellVariantChange: (variant: AppShellVariant) => void
  onCompanyChange: (company: Company) => void
  onLogout: () => void
}) {
  const [confirm, setConfirm] = useState<ConfirmState | null>(null)
  // Section access follows role permissions (backend-enforced); the
  // defaults keep the historical admin/operator split.
  const canSettings = hasPermission(user, 'company.settings')
  const canUsers = hasPermission(user, 'users.manage')
  const canUpdate = hasPermission(user, 'update.manage')
  const admin = canSettings || canUsers || canUpdate

  return (
    <Stack>
      <PageHeader
        title="Settings"
        description={
          admin
            ? 'Company profile and logo, users, leave categories, holidays, backup, updates, appearance and edition information.'
            : 'Company profile, leave categories, holidays, backup status and appearance. Configuration changes need the relevant permission (Roles & permissions).'
        }
      />
      <Tabs defaultValue="company">
        <TabList aria-label="Settings sections">
          <Tab value="company">Company</Tab>
          {canUsers ? <Tab value="users">Users</Tab> : null}
          <Tab value="leave-categories">Leave categories</Tab>
          <Tab value="holidays">Holidays</Tab>
          <Tab value="backup">Backup &amp; restore</Tab>
          {canUpdate ? <Tab value="updates">Updates</Tab> : null}
          <Tab value="appearance">Appearance</Tab>
          <Tab value="edition">Edition &amp; session</Tab>
        </TabList>
        <TabPanel value="company">
          <Stack>
            <CompanyForm
              company={company}
              readOnly={!canSettings}
              onSaved={(saved) => {
                onCompanyChange(saved)
                toast.success('Company settings saved.')
              }}
            />
            <CompanyLogo
              company={company}
              isAdmin={canSettings}
              setConfirm={setConfirm}
              onCompanyChange={onCompanyChange}
            />
          </Stack>
        </TabPanel>
        {canUsers ? (
          <TabPanel value="users">
            <Users
              currentUser={user}
              setConfirm={setConfirm}
              onLogout={onLogout}
            />
          </TabPanel>
        ) : null}
        <TabPanel value="leave-categories">
          <LeaveCategories isAdmin={canSettings} setConfirm={setConfirm} />
        </TabPanel>
        <TabPanel value="holidays">
          <Holidays isAdmin={canSettings} setConfirm={setConfirm} />
        </TabPanel>
        <TabPanel value="backup">
          <BackupRestore
            canCreate={hasPermission(user, 'backup.create')}
            canConfig={hasPermission(user, 'backup.config')}
            canRestore={hasPermission(user, 'backup.restore')}
            canExportAll={hasPermission(user, 'export.all')}
            setConfirm={setConfirm}
          />
        </TabPanel>
        {canUpdate ? (
          <TabPanel value="updates">
            <Updates setConfirm={setConfirm} />
          </TabPanel>
        ) : null}
        <TabPanel value="appearance">
          <Appearance
            shellVariant={shellVariant}
            onShellVariantChange={onShellVariantChange}
          />
        </TabPanel>
        <TabPanel value="edition">
          <Stack>
            <EditionInfo company={company} />
            <PageSection title="Session">
              <Stack>
                <p>
                  Signed in as {user.display_name} ({user.username}, {user.role}
                  ). Lock the application when you step away. It also locks
                  automatically after {company.auto_lock_minutes} minute(s) of
                  inactivity (0 disables auto-lock).
                </p>
                <Inline>
                  <Button type="button" variant="secondary" onClick={onLogout}>
                    Lock / sign out
                  </Button>
                </Inline>
              </Stack>
            </PageSection>
          </Stack>
        </TabPanel>
      </Tabs>
      <ConfirmDialog state={confirm} onClose={() => setConfirm(null)} />
    </Stack>
  )
}
