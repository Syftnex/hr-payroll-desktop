import { useCallback, useEffect, useRef, useState } from 'react'
import { toast } from '@syftnex/ui'
import type { AppShellVariant } from '@syftnex/ui'
import {
  ApiError,
  api,
  errorMessage,
  setCurrentUserId,
  setToken,
} from '../services/api'
import type {
  AppNotification,
  Company,
  NotificationList,
  SessionResponse,
  SetupStatus,
  User,
} from '../services/api'
import type { View } from '../features/dashboard/DashboardPage'
import {
  employeeRoutePath,
  parseEmployeeRoute,
} from '../features/employees/EmployeeFormPage'
import type { EmployeeRoute } from '../features/employees/EmployeeFormPage'
import { useLoad } from '../shared/ui'
import { NAV_ITEMS } from './navigation'

export type Phase =
  | { kind: 'checking' }
  | { kind: 'setup'; status: SetupStatus }
  | { kind: 'login'; companyName: string | null; notice: string | null }
  | { kind: 'app'; user: User; company: Company }
  | { kind: 'unreachable'; message: string }

export function useAppSession() {
  const [phase, setPhase] = useState<Phase>({ kind: 'checking' })
  // Hash routes: #<view> for sections, #employees/new and
  // #employees/:id/edit for the employee form pages, so back/forward
  // and the shell breadcrumbs follow the page on screen.
  const [employeeRoute, setEmployeeRoute] = useState<EmployeeRoute>(
    () => parseEmployeeRoute(window.location.hash) ?? { kind: 'list' },
  )
  const [view, setView] = useState<View>(() => {
    if (parseEmployeeRoute(window.location.hash)) return 'employees'
    const item = NAV_ITEMS.find(
      (entry) => `#${entry.view}` === window.location.hash,
    )
    return item?.view ?? 'dashboard'
  })

  // Sidebar layout (SidebarLayoutPicker): grouped is the default;
  // modular shows the module rail, simple flattens the groups. The
  // host owns persistence (docs/api.md), kept in localStorage.
  const [shellVariant, setShellVariant] = useState<AppShellVariant>(() => {
    const saved = window.localStorage.getItem('hrpayroll-shell-variant')
    return saved === 'modular' || saved === 'simple' ? saved : 'grouped'
  })
  const changeShellVariant = useCallback((next: AppShellVariant) => {
    setShellVariant(next)
    window.localStorage.setItem('hrpayroll-shell-variant', next)
  }, [])

  // Header notifications: real per-user data from /api/notifications
  // (leave, payroll, backup, employee limit, attendance corrections).
  const [notifications, setNotifications] = useState<AppNotification[]>([])
  const [unreadCount, setUnreadCount] = useState(0)
  const [upgradeOpen, setUpgradeOpen] = useState(false)
  // Loads on entering the app and on page change (events happen
  // inside pages); the interval/focus effect below reloads it.
  const notificationsLoad = useLoad<NotificationList | null>(
    () =>
      phase.kind === 'app'
        ? api<NotificationList>('/notifications?limit=50')
        : Promise.resolve(null),
    [phase.kind, view],
  )
  const notificationsLoading = notificationsLoad.loading
  const notificationsError = notificationsLoad.error
    ? errorMessage(notificationsLoad.error)
    : null
  const loadNotifications = notificationsLoad.reload
  const [syncedNotifications, setSyncedNotifications] =
    useState<NotificationList | null>(null)
  if (
    notificationsLoad.data &&
    notificationsLoad.data !== syncedNotifications
  ) {
    setSyncedNotifications(notificationsLoad.data)
    setNotifications(notificationsLoad.data.items)
    setUnreadCount(notificationsLoad.data.unread_count)
  }

  const goTo = useCallback((next: View) => {
    setEmployeeRoute({ kind: 'list' })
    setView(next)
  }, [])
  const phaseRef = useRef(phase)
  useEffect(() => {
    phaseRef.current = phase
  }, [phase])

  const startSession = useCallback(
    (session: SessionResponse) => {
      setToken(session.token)
      // Keep a deep-linked page (e.g. #employees/new) across sign-in;
      // otherwise land on the dashboard as before.
      const hash = window.location.hash
      if (
        !parseEmployeeRoute(hash) &&
        !NAV_ITEMS.some((item) => `#${item.view}` === hash)
      ) {
        goTo('dashboard')
      }
      setCurrentUserId(session.user.id)
      setPhase({ kind: 'app', user: session.user, company: session.company })
      toast.success(`Signed in to ${session.company.name}`, {
        description: `Welcome, ${session.user.display_name}.`,
      })
    },
    [goTo],
  )

  const logout = useCallback(async (notice: string | null) => {
    const companyName =
      phaseRef.current.kind === 'app' ? phaseRef.current.company.name : null
    try {
      await api('/auth/logout', { method: 'POST' })
    } catch {
      // Local lock must succeed even if the service is unreachable.
    }
    setToken(null)
    setPhase({ kind: 'login', companyName, notice })
  }, [])

  const [bootAttempt, setBootAttempt] = useState(0)
  const retryBoot = useCallback(() => {
    setPhase({ kind: 'checking' })
    setBootAttempt((attempt) => attempt + 1)
  }, [])

  useEffect(() => {
    let cancelled = false
    // The sidecar can still be starting (first launch, antivirus scan
    // on Windows) when the page loads. Retry for up to ~30s instead
    // of landing on "Service unavailable" on the first failure.
    async function boot() {
      for (let attempt = 0; ; attempt += 1) {
        try {
          await bootOnce()
          return
        } catch (caught) {
          const transient =
            caught instanceof ApiError &&
            (caught.status === 0 ||
              caught.status >= 500 ||
              caught.message.includes('unexpected response'))
          if (cancelled) return
          if (!transient || attempt >= 30) {
            setPhase({ kind: 'unreachable', message: errorMessage(caught) })
            return
          }
          await new Promise((resolve) => window.setTimeout(resolve, 1000))
          if (cancelled) return
        }
      }
    }
    async function bootOnce() {
      const status = await api<SetupStatus>('/setup/status')
      if (cancelled) return
      if (!status.setup_complete) {
        setPhase({ kind: 'setup', status })
        return
      }
      // Restore the session from the HttpOnly cookie (the
      // in-memory token does not survive a reload). A 401 simply
      try {
        const me = await api<{ user: User; company: Company }>('/auth/me')
        if (!cancelled) {
          setCurrentUserId(me.user.id)
          setPhase({ kind: 'app', user: me.user, company: me.company })
        }
        return
      } catch (caught) {
        if (caught instanceof ApiError && caught.status === 401) {
          setToken(null)
        } else {
          throw caught
        }
      }
      if (!cancelled)
        setPhase({
          kind: 'login',
          companyName: status.company_name,
          notice: status.restart_required
            ? `A different data directory is configured${status.configured_data_dir ? ` (${status.configured_data_dir})` : ''} and will apply on next launch. Restart the application to use it; until then the current data directory${status.data_dir ? ` (${status.data_dir})` : ''} stays in use.`
            : null,
        })
    }
    void boot()
    return () => {
      cancelled = true
    }
  }, [bootAttempt])

  // Keep retrying in the background while unreachable, so the app
  // recovers on its own once the backend is up.
  useEffect(() => {
    if (phase.kind !== 'unreachable') return
    const timer = window.setTimeout(
      () => setBootAttempt((attempt) => attempt + 1),
      5000,
    )
    return () => window.clearTimeout(timer)
  }, [phase.kind])

  // Auto-lock after company-configured inactivity.
  const autoLockMinutes =
    phase.kind === 'app' ? phase.company.auto_lock_minutes : 0
  useEffect(() => {
    if (phase.kind !== 'app' || autoLockMinutes <= 0) return
    let timer = 0
    const arm = () => {
      window.clearTimeout(timer)
      timer = window.setTimeout(() => {
        void logout('Locked after inactivity. Sign in again to continue.')
      }, autoLockMinutes * 60_000)
    }
    const events = ['pointerdown', 'keydown', 'touchstart'] as const
    arm()
    for (const event of events) window.addEventListener(event, arm)
    return () => {
      window.clearTimeout(timer)
      for (const event of events) window.removeEventListener(event, arm)
    }
  }, [phase.kind, autoLockMinutes, logout])

  // Also refresh notifications every 30s and when the window regains
  // focus (the initial/page-change load is the useLoad above).
  const reloadNotificationsRef = useRef(loadNotifications)
  useEffect(() => {
    reloadNotificationsRef.current = loadNotifications
  })
  useEffect(() => {
    if (phase.kind !== 'app') return
    const reload = () => reloadNotificationsRef.current()
    const timer = window.setInterval(reload, 30_000)
    window.addEventListener('focus', reload)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener('focus', reload)
    }
  }, [phase.kind])

  // Keep the hash on the page being shown (employee form pages
  // included) and follow browser back/forward.
  useEffect(() => {
    if (phase.kind !== 'app') return
    const path =
      view === 'employees' ? employeeRoutePath(employeeRoute) : `#${view}`
    if (window.location.hash !== path) window.location.hash = path
  }, [phase.kind, view, employeeRoute])

  useEffect(() => {
    function onHashChange() {
      const route = parseEmployeeRoute(window.location.hash)
      if (route) {
        setView('employees')
        setEmployeeRoute((current) =>
          current.kind === route.kind &&
          (route.kind !== 'edit' ||
            (current.kind === 'edit' && current.id === route.id))
            ? current
            : route,
        )
        return
      }
      const item = NAV_ITEMS.find(
        (entry) => `#${entry.view}` === window.location.hash,
      )
      if (item) goTo(item.view)
    }
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [goTo])

  return {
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
    retryBoot,
  }
}
