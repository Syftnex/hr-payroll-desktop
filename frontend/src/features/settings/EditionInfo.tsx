import { PageSection, Stack, StatusBadge, SummaryTable } from '@syftnex/ui'
import type { Company } from '../../services/api'

export function EditionInfo({ company }: { company: Company }) {
  const rows: Array<[string, string]> = [
    ['Company', `${company.name} (one company per installation)`],
    ['Active employees', 'Up to 10 included; archived records stay viewable'],
    [
      'Deployment',
      'Single computer, offline-first, loopback-only local service',
    ],
    ['Data ownership', 'Backup, restore and CSV export always available'],
  ]
  return (
    <PageSection
      title="Edition"
      actions={<StatusBadge tone="info">Free HR Payroll</StatusBadge>}
    >
      <Stack>
        <SummaryTable>
          <caption>Free HR Payroll details</caption>
          <tbody>
            {rows.map(([label, value]) => (
              <tr key={label}>
                <th scope="row">{label}</th>
                <td>{value}</td>
              </tr>
            ))}
          </tbody>
        </SummaryTable>
        <p>
          Need more than 10 active employees, multiple companies, LAN or cloud
          access, biometric attendance or automated statutory calculations?
          Those are outside free HR Payroll. Visit <strong>syftnex.com</strong>{' '}
          for upgrade information — your local records and exports remain
          accessible either way.
        </p>
      </Stack>
    </PageSection>
  )
}
