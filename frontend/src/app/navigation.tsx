import { lazy } from 'react'
import type { NavigationEntryConfig, NavigationModuleConfig } from '@syftnex/ui'
import {
  CalendarCheck,
  CalendarOff,
  FileBarChart,
  LayoutGrid,
  ScrollText,
  SettingsIcon,
  ShieldCheck,
  Users,
  Wallet,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { hasPermission } from '../services/api'
import type { User } from '../services/api'
import type { View } from '../features/dashboard/DashboardPage'

// Route-level code splitting: each feature page is its own chunk,
// loaded on first navigation instead of in the initial bundle. The
// auth pages stay in the main chunk (they are the first paint).
export const DashboardPage = lazy(() =>
  import('../features/dashboard/DashboardPage').then((module) => ({
    default: module.DashboardPage,
  })),
)

export const EmployeesPage = lazy(() =>
  import('../features/employees/EmployeesPage').then((module) => ({
    default: module.EmployeesPage,
  })),
)

export const AttendancePage = lazy(() =>
  import('../features/attendance/AttendancePage').then((module) => ({
    default: module.AttendancePage,
  })),
)

export const LeavePage = lazy(() =>
  import('../features/leave/LeavePage').then((module) => ({
    default: module.LeavePage,
  })),
)

export const PayrollPage = lazy(() =>
  import('../features/payroll/PayrollPage').then((module) => ({
    default: module.PayrollPage,
  })),
)

export const ReportsPage = lazy(() =>
  import('../features/reports/ReportsPage').then((module) => ({
    default: module.ReportsPage,
  })),
)

export const RolesPage = lazy(() =>
  import('../features/security/RolesPage').then((module) => ({
    default: module.RolesPage,
  })),
)

export const AuditLogPage = lazy(() =>
  import('../features/security/AuditLogPage').then((module) => ({
    default: module.AuditLogPage,
  })),
)

export const SettingsPage = lazy(() =>
  import('../features/settings/SettingsPage').then((module) => ({
    default: module.SettingsPage,
  })),
)

export interface NavItem {
  view: View
  label: string
  icon: LucideIcon
}

/** Grouped sidebar navigation, matching the enterprise baseline shell. */
export const NAV_GROUPS: { id: string; label: string; items: NavItem[] }[] = [
  {
    id: 'workspace',
    label: 'Workspace',
    items: [{ view: 'dashboard', label: 'Overview', icon: LayoutGrid }],
  },
  {
    id: 'people',
    label: 'People',
    items: [
      { view: 'employees', label: 'Employees', icon: Users },
      { view: 'attendance', label: 'Attendance', icon: CalendarCheck },
      { view: 'leave', label: 'Leave', icon: CalendarOff },
      { view: 'payroll', label: 'Payroll', icon: Wallet },
    ],
  },
  {
    id: 'system',
    label: 'System',
    items: [
      { view: 'reports', label: 'Reports', icon: FileBarChart },
      { view: 'roles', label: 'Roles & permissions', icon: ShieldCheck },
      { view: 'audit-log', label: 'Audit log', icon: ScrollText },
      { view: 'settings', label: 'Settings', icon: SettingsIcon },
    ],
  },
]

export const NAV_ITEMS = NAV_GROUPS.flatMap((group) =>
  group.items.map((item) => ({ ...item, group: group.label })),
)

/** Icon per notification kind in the header NotificationMenu. */
export function notificationIcon(kind: string) {
  if (kind.startsWith('leave')) return <CalendarOff size={16} />
  if (kind.startsWith('payroll')) return <Wallet size={16} />
  if (kind.startsWith('backup')) return <SettingsIcon size={16} />
  if (kind === 'employee_limit_reached') return <Users size={16} />
  if (kind === 'attendance_correction') return <CalendarCheck size={16} />
  return <LayoutGrid size={16} />
}

export function notificationTimestamp(createdAt: string): string {
  const date = new Date(createdAt)
  if (Number.isNaN(date.getTime())) return createdAt
  return date.toLocaleString('en-GB', {
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export function buildShellNavigation(
  user: User,
  view: View,
  goTo: (next: View) => void,
) {
  // Roles/audit nav entries follow the role's effective permissions;
  // the pages themselves also handle a 403 (revoked after sign-in).
  const navGroups = NAV_GROUPS.map((group) => ({
    ...group,
    items: group.items.filter((item) => {
      if (item.view === 'roles') return hasPermission(user, 'roles.view')
      if (item.view === 'audit-log')
        return (
          hasPermission(user, 'audit.view_own') ||
          hasPermission(user, 'audit.view_all')
        )
      return true
    }),
  })).filter((group) => group.items.length > 0)
  const navItems = navGroups.flatMap((group) =>
    group.items.map((item) => ({ ...item, group: group.label })),
  )

  // Hash hrefs give Navigation its active-state matching; onSelect keeps
  // navigation in-app (no route change), exactly as the button nav did.
  const navigation: NavigationEntryConfig[] = navGroups.map((group) => ({
    id: group.id,
    label: group.label,
    collapsible: true,
    defaultOpen: true,
    items: group.items.map((item) => {
      const Icon = item.icon
      return {
        id: item.view,
        label: item.label,
        href: `#${item.view}`,
        exact: item.view !== 'employees',
        icon: <Icon size={18} />,
        onSelect: (event) => {
          event.preventDefault()
          goTo(item.view)
        },
      }
    }),
  }))

  // Modular shell: one module per nav group, rail on the left and the
  // module's own items in the panel. Switching module opens its first
  // page so the content always matches the rail selection.
  const modules: NavigationModuleConfig[] = navGroups.flatMap(
    (group, index) => {
      const first = group.items[0]
      const entry = navigation[index]
      if (!first || !entry) return []
      const Icon = first.icon
      return [
        {
          id: group.id,
          label: group.label,
          icon: <Icon size={18} />,
          navigation: [entry],
        },
      ]
    },
  )
  const activeModuleId =
    navGroups.find((group) => group.items.some((item) => item.view === view))
      ?.id ?? 'workspace'

  const current = NAV_ITEMS.find((item) => item.view === view)
  return { navGroups, navItems, navigation, modules, activeModuleId, current }
}
