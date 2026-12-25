import {
  PageSection,
  SidebarLayoutPicker,
  Stack,
  StatusBadge,
  SummaryTable,
} from '@syftnex/ui'
import type { AppShellVariant } from '@syftnex/ui'

export const SIDEBAR_LAYOUTS: {
  id: AppShellVariant
  label: string
  description: string
}[] = [
  {
    id: 'grouped',
    label: 'Grouped',
    description:
      'Navigation grouped under Workspace, People and System headings.',
  },
  {
    id: 'modular',
    label: 'Modules',
    description:
      'A module rail on the left; the panel shows the selected module.',
  },
  {
    id: 'simple',
    label: 'Simple',
    description: 'One flat navigation list without group headings.',
  },
]

/**
 * Sidebar layout picker in Settings (docs/api.md: use SidebarLayoutPicker
 * in the switcher footer or a settings page, passing the same value as
 * the shell variant). The host owns persistence — App.tsx keeps the
 * choice in localStorage on this computer; it is not company data and
 * needs no administrator account.
 */
export function Appearance({
  shellVariant,
  onShellVariantChange,
}: {
  shellVariant: AppShellVariant
  onShellVariantChange: (variant: AppShellVariant) => void
}) {
  return (
    <PageSection
      title="Sidebar layout"
      description="Choose how the sidebar is arranged. The same picker is in the company dialog at the top of the sidebar. Your choice is remembered on this computer only."
    >
      <Stack>
        <SidebarLayoutPicker
          value={shellVariant}
          onChange={onShellVariantChange}
        />
        <SummaryTable aria-label="Sidebar layout options">
          <thead>
            <tr>
              <th scope="col">Layout</th>
              <th scope="col">Arrangement</th>
              <th scope="col">Current</th>
            </tr>
          </thead>
          <tbody>
            {SIDEBAR_LAYOUTS.map((layout) => (
              <tr key={layout.id}>
                <th scope="row">{layout.label}</th>
                <td>{layout.description}</td>
                <td>
                  {shellVariant === layout.id ? (
                    <StatusBadge tone="success">In use</StatusBadge>
                  ) : (
                    '—'
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </SummaryTable>
      </Stack>
    </PageSection>
  )
}
