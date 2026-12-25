import {
  Button,
  Dialog,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Grid,
  Inline,
  Stack,
  toast,
} from '@syftnex/ui'
import { api } from '../services/api'
import {
  ArrowUpRight,
  Blocks,
  Building,
  Cloud,
  HeartHandshake,
  Landmark,
  ScanFace,
  Shield,
  Smartphone,
  Target,
  UserPlus,
  UserRound,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

/** Full Syftnex HR & Payroll product page (Upgrade dialog target). */
const UPGRADE_URL = 'https://syftnex.com/product/hr-payroll/'

/**
 * Open the product page in the system browser. window.open does not
 * leave the desktop webview, so the local backend opens the page;
 * the plain browser path stays as a fallback (web preview, or a
 * machine where the backend could not launch a browser).
 */
async function openUpgradePage() {
  try {
    const result = await api<{ opened: boolean }>('/upgrade/open', {
      method: 'POST',
    })
    if (result.opened) return
  } catch {
    // Fall through to the browser path below.
  }
  if (!window.open(UPGRADE_URL, '_blank', 'noopener,noreferrer')) {
    toast.error(`Open ${UPGRADE_URL} in your browser to upgrade.`)
  }
}

/**
 * Features of the full Syftnex HR & Payroll product, shown in the
 * sidebar Upgrade dialog. Free HR Payroll stays free
 * and offline; the full product adds the items below.
 */
const UPGRADE_FEATURES: { icon: LucideIcon; title: string; body: string }[] = [
  {
    icon: Shield,
    title: 'AI-powered fraud detection',
    body: 'Flags unusual payroll and attendance patterns for review.',
  },
  {
    icon: UserRound,
    title: 'Employee self-service (ESS) portal',
    body: 'Employees view payslips and request leave themselves.',
  },
  {
    icon: Smartphone,
    title: 'Mobile app',
    body: 'Attendance, leave and payslips from a phone.',
  },
  {
    icon: Building,
    title: 'Multi-branch',
    body: 'Branches and departments in one system.',
  },
  {
    icon: ScanFace,
    title: 'Biometric attendance (ZKTeco)',
    body: 'Fingerprint and face devices feed attendance directly.',
  },
  {
    icon: Landmark,
    title: 'Statutory payroll',
    body: 'Automatic tax calculation built in.',
  },
  {
    icon: UserPlus,
    title: 'Recruitment & onboarding',
    body: 'Hiring pipeline through to the employee record.',
  },
  {
    icon: Target,
    title: 'Performance management',
    body: 'Goals, reviews and appraisals in one place.',
  },
  {
    icon: HeartHandshake,
    title: 'Benefits administration',
    body: 'Allowances, loans and benefit plans tracked per employee.',
  },
  {
    icon: Blocks,
    title: 'API integrations',
    body: 'Connect accounting and other business tools.',
  },
  {
    icon: Cloud,
    title: 'Unlimited employees & cloud',
    body: 'No 10-employee limit, access from anywhere.',
  },
]

/** Sidebar Upgrade dialog: what the full product adds. Extracted
 * from App so it can be tested without booting the whole shell. */
export function UpgradeDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="upgrade-dialog">
        <DialogHeader>
          <DialogTitle>Upgrade to Syftnex HR &amp; Payroll</DialogTitle>
          <DialogDescription>
            Free HR Payroll covers one company, up to 10 active employees, on
            this computer. The full Syftnex HR &amp; Payroll product adds:
          </DialogDescription>
        </DialogHeader>
        <DialogBody>
          <Grid>
            {UPGRADE_FEATURES.map((feature) => {
              const Icon = feature.icon
              return (
                <Stack key={feature.title}>
                  <Inline>
                    <Icon size={18} />
                    <strong>{feature.title}</strong>
                  </Inline>
                  <span>{feature.body}</span>
                </Stack>
              )
            })}
          </Grid>
        </DialogBody>
        <DialogFooter>
          <Button
            type="button"
            variant="quiet"
            onClick={() => onOpenChange(false)}
          >
            Not now
          </Button>
          <Button
            type="button"
            variant="primary"
            trailingIcon={<ArrowUpRight size={16} />}
            onClick={() => void openUpgradePage()}
          >
            Upgrade
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
