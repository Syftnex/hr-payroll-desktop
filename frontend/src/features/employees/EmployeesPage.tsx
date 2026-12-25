import type { Company } from '../../services/api'
import { EmployeeFormPage } from './EmployeeFormPage'
import type { EmployeeRoute } from './EmployeeFormPage'
import { EmployeeListPage } from './EmployeeListPage'

export function EmployeesPage({
  company,
  route,
  onRouteChange,
}: {
  company: Company
  route: EmployeeRoute
  onRouteChange: (route: EmployeeRoute) => void
}) {
  if (route.kind !== 'list') {
    return (
      <EmployeeFormPage
        route={route}
        onBack={() => onRouteChange({ kind: 'list' })}
      />
    )
  }
  return <EmployeeListPage company={company} onRouteChange={onRouteChange} />
}
