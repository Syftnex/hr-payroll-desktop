import { Suspense } from 'react'
import './app.css'
import {
  AppBrand,
  AppFooter,
  AppShell,
  AuthPage,
  Avatar,
  Button,
  ErrorState,
  GlobalSearchTrigger,
  IconButton,
  HelpMenu,
  Inline,
  NotificationMenu,
  OrganizationSwitcher,
  SidebarLayoutPicker,
  Stack,
  ThemeSwitcher,
  UserMenu,
  toast,
} from '@syftnex/ui'
import { Sparkles } from 'lucide-react'
import { api, errorMessage, hasPermission } from '../services/api'
import type { AppNotification } from '../services/api'
import { LoginPage, SetupWizard } from '../features/auth/AuthPages'
import { UpgradeDialog } from './UpgradeDialog'
import {
  employeeRoutePath,
  parseEmployeeRoute,
} from '../features/employees/EmployeeFormPage'
import { Loading, PageSkeleton, PRODUCT_BRANDING } from '../shared/ui'
import { useAppSession } from './useAppSession'
import {
  DashboardPage,
  EmployeesPage,
  AttendancePage,
  LeavePage,
  PayrollPage,
  ReportsPage,
  RolesPage,
  AuditLogPage,
  SettingsPage,
  NAV_ITEMS,
  notificationIcon,
  notificationTimestamp,
  buildShellNavigation,
} from './navigation'

export function App() {
  const {
    phase,
    setPhase,
    employeeRoute,
    setEmployeeRoute,
    view,
    setView,
    shellVariant,
    notifications,
    setNotifications,
    unreadCount,
    setUnreadCount,
    upgradeOpen,
    setUpgradeOpen,
    changeShellVariant,
    notificationsLoading,
    notificationsError,
    loadNotifications,
    goTo,
    startSession,
    logout,
  } = useAppSession()

  if (phase.kind === 'checking') {
    return (
      <AuthPage
        title="Syftnex HR & Payroll"
        brand={<AppBrand branding={PRODUCT_BRANDING} />}
        description="Free HR Payroll"
      >
        <Stack>
          <Loading label="Starting Syftnex HR & Payroll…" />
          <PageSkeleton label="Starting Syftnex HR & Payroll…" />
        </Stack>
      </AuthPage>
    )
  }

  if (phase.kind === 'unreachable') {
    return (
      <AuthPage
        title="Service unavailable"
        brand={<AppBrand branding={PRODUCT_BRANDING} />}
        appearance={<ThemeSwitcher />}
        description="The local backend should be running on this computer (127.0.0.1:8765). Restart the application, then reload this page. Your data has not been changed."
      >
        <ErrorState
          action={
            <Button
              type="button"
              variant="primary"
              onClick={() => window.location.reload()}
            >
              Try again
            </Button>
          }
        >
          {phase.message}
        </ErrorState>
      </AuthPage>
    )
  }

  if (phase.kind === 'setup') {
    return <SetupWizard status={phase.status} onComplete={startSession} />
  }

  if (phase.kind === 'login') {
    return (
      <LoginPage
        companyName={phase.companyName}
        notice={phase.notice}
        onLogin={startSession}
      />
    )
  }

  const { user, company } = phase

  const { navGroups, navItems, navigation, modules, activeModuleId, current } =
    buildShellNavigation(user, view, goTo)

  async function markNotificationRead(id: number) {
    // Optimistic: the menu reflects the click immediately.
    setNotifications((items) =>
      items.map((item) => (item.id === id ? { ...item, read: true } : item)),
    )
    setUnreadCount((count) => Math.max(0, count - 1))
    try {
      const data = await api<{ unread_count: number }>(
        `/notifications/${id}/read`,
        { method: 'POST' },
      )
      setUnreadCount(data.unread_count)
    } catch (caught) {
      toast.error(errorMessage(caught))
      loadNotifications()
    }
  }

  async function markAllNotificationsRead() {
    setNotifications((items) => items.map((item) => ({ ...item, read: true })))
    setUnreadCount(0)
    try {
      await api('/notifications/read-all', { method: 'POST' })
    } catch (caught) {
      toast.error(errorMessage(caught))
      loadNotifications()
    }
  }

  function openNotification(item: AppNotification) {
    if (!item.read) void markNotificationRead(item.id)
    const target = NAV_ITEMS.find((entry) => entry.view === item.view)
    if (target) goTo(target.view)
  }

  // Single-company desktop: the switcher shows the company card from the
  // baseline; selecting it is a no-op and managing goes to Settings.
  // Clicking it opens the switcher dialog (docs/api.md: the optional
  // `dialog` object with intro/footerTitle/footer slots); the sidebar
  // layout picker lives in that dialog footer — not in the sidebar
  // footer — and also in Settings > Appearance. Both pickers pass the
  // same value as the shell variant; persistence stays host-owned in
  // localStorage (changeShellVariant above).
  const switcherOptions = [{ id: String(company.id), name: company.name }]
  const switcherManageAction = {
    label: 'Company settings',
    onSelect: () => goTo('settings'),
  }
  const switcherDialog = {
    intro: (
      <p>
        <small>
          This desktop edition holds one company, stored on this computer.
          Choose how the sidebar is arranged; the choice is remembered on this
          computer.
        </small>
      </p>
    ),
    footerTitle: 'Sidebar layout',
    footer: (
      <SidebarLayoutPicker value={shellVariant} onChange={changeShellVariant} />
    ),
  }

  return (
    <AppShell
      variant={shellVariant}
      modules={modules}
      activeModuleId={activeModuleId}
      onModuleChange={(_id, mod) => {
        const group = navGroups.find((entry) => entry.id === mod.id)
        const first = group?.items[0]
        if (first) goTo(first.view)
      }}
      branding={{
        // Three separated layers (docs/branding-guide.md): product is the
        // app, organization is the signed-in company (shown in the
        // switcher, never replacing product), platform is Syftnex.
        product: {
          ...PRODUCT_BRANDING.product,
          // Product lockup from PRODUCT_BRANDING (rounded-square X +
          // 'HR Payroll'); compact icon serves the collapsed rail.
        },
        organization: { name: company.name },
        platform: { name: 'Syftnex' },
      }}
      switcher={
        <OrganizationSwitcher
          options={switcherOptions}
          selectedId={String(company.id)}
          onSelect={() => undefined}
          manageAction={switcherManageAction}
          triggerOrganization={{ name: company.name }}
          dialog={switcherDialog}
        />
      }
      compactSwitcher={
        <OrganizationSwitcher
          compact
          options={switcherOptions}
          selectedId={String(company.id)}
          onSelect={() => undefined}
          manageAction={switcherManageAction}
          triggerOrganization={{ name: company.name }}
          dialog={switcherDialog}
        />
      }
      navigation={navigation}
      currentPath={
        view === 'employees' ? employeeRoutePath(employeeRoute) : `#${view}`
      }
      onNavigate={(href) => {
        const route = parseEmployeeRoute(href)
        if (route) {
          setView('employees')
          setEmployeeRoute(route)
          return
        }
        const next = NAV_ITEMS.find((item) => `#${item.view}` === href)
        if (next) goTo(next.view)
      }}
      breadcrumbs={
        view === 'employees' && employeeRoute.kind !== 'list'
          ? [
              { label: current?.group ?? '' },
              { label: 'Employees', href: '#employees' },
              {
                label:
                  employeeRoute.kind === 'new'
                    ? 'Add employee'
                    : `Edit ${employeeRoute.name ?? 'employee'}`,
              },
            ]
          : [{ label: current?.group ?? '' }, { label: current?.label ?? '' }]
      }
      search={
        <GlobalSearchTrigger
          label="Search workspace"
          shortcut="Mod+K"
          commands={[
            ...navItems.map((item) => {
              const Icon = item.icon
              return {
                id: item.view,
                label: item.label,
                group: item.group,
                keywords: [item.view],
                icon: <Icon size={16} />,
                disabled: item.view === view,
                onSelect: () => goTo(item.view),
              }
            }),
            {
              id: 'lock',
              label: 'Lock / sign out',
              group: 'Session',
              keywords: ['logout', 'lock', 'sign out'],
              onSelect: () => void logout('Signed out.'),
            },
          ]}
        />
      }
      headerTrailing={
        <Inline>
          <ThemeSwitcher />
          <HelpMenu
            shortcuts={[
              { keys: 'Ctrl K / ⌘ K', description: 'Search workspace' },
            ]}
            version={__APP_VERSION__}
          />
          <NotificationMenu
            label="Notifications"
            emptyText="No notifications yet. Leave, payroll, backup and attendance events will appear here."
            loading={notificationsLoading && notifications.length === 0}
            {...(notificationsError && notifications.length === 0
              ? {
                  error: notificationsError,
                  onRetry: () => loadNotifications(),
                }
              : {})}
            unreadCount={unreadCount}
            onMarkRead={(id) => void markNotificationRead(Number(id))}
            onMarkAllRead={() => void markAllNotificationsRead()}
            notifications={notifications.map((item) => ({
              id: String(item.id),
              title: item.title,
              ...(item.body ? { description: item.body } : {}),
              timestamp: notificationTimestamp(item.created_at),
              read: item.read,
              group: item.read ? 'Earlier' : 'Unread',
              icon: notificationIcon(item.kind),
              href: `#${item.view}`,
              onSelect: () => openNotification(item),
            }))}
          />
          <UserMenu
            user={{
              name: user.display_name,
              email: user.username,
              role: user.role,
              avatar: <Avatar name={user.display_name} />,
            }}
            includeThemeControl={false}
            onSettings={() => goTo('settings')}
            onSignOut={() => void logout('Signed out.')}
          />
        </Inline>
      }
      sidebarFooter={
        <Stack>
          <Button
            type="button"
            variant="primary"
            fullWidth
            leadingIcon={<Sparkles size={16} />}
            onClick={() => setUpgradeOpen(true)}
          >
            Upgrade
          </Button>
          <span>Offline · this computer only</span>
        </Stack>
      }
      compactSidebarFooter={
        <IconButton
          type="button"
          variant="primary"
          aria-label="Upgrade"
          onClick={() => setUpgradeOpen(true)}
        >
          <Sparkles size={16} />
        </IconButton>
      }
      footer={<AppFooter attribution="Powered by Syftnex" />}
      contentWidth="full"
    >
      <Stack>
        <Suspense fallback={<PageSkeleton label="Loading page…" />}>
          {view === 'dashboard' ? (
            <DashboardPage
              company={company}
              isAdmin={hasPermission(user, 'backup.create')}
              onNavigate={goTo}
            />
          ) : null}
          {view === 'employees' ? (
            <EmployeesPage
              company={company}
              route={employeeRoute}
              onRouteChange={setEmployeeRoute}
            />
          ) : null}
          {view === 'attendance' ? <AttendancePage /> : null}
          {view === 'leave' ? <LeavePage /> : null}
          {view === 'payroll' ? (
            <PayrollPage
              company={company}
              canFinalize={hasPermission(user, 'payroll.finalize')}
              canAdjust={hasPermission(user, 'payroll.adjust')}
              canRecordPayment={hasPermission(user, 'payroll.payment')}
            />
          ) : null}
          {view === 'reports' ? <ReportsPage /> : null}
          {view === 'roles' ? <RolesPage /> : null}
          {view === 'audit-log' ? <AuditLogPage /> : null}
          {view === 'settings' ? (
            <SettingsPage
              company={company}
              user={user}
              shellVariant={shellVariant}
              onShellVariantChange={changeShellVariant}
              onCompanyChange={(saved) =>
                setPhase({ kind: 'app', user, company: saved })
              }
              onLogout={() => void logout('Signed out.')}
            />
          ) : null}
        </Suspense>
      </Stack>
      <UpgradeDialog open={upgradeOpen} onOpenChange={setUpgradeOpen} />
    </AppShell>
  )
}
