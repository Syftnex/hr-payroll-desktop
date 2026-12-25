import {
  Alert,
  Avatar,
  Button,
  Drawer,
  DrawerBody,
  DrawerContent,
  DrawerDescription,
  DrawerFooter,
  DrawerHeader,
  DrawerTitle,
  Inline,
  PageSection,
  Skeleton,
  Stack,
  StatusBadge,
  SummaryTable,
} from '@syftnex/ui'
import { api, errorMessage } from '../../services/api'
import type { Company, Employee, SalaryStructure } from '../../services/api'
import { useLoad } from '../../shared/ui'
import { SalaryEditor } from './SalaryEditor'

export function EmployeeDetail({
  company,
  employeeId,
  onBack,
  onEdit,
}: {
  company: Company
  employeeId: number
  onBack: () => void
  onEdit: (employee: Employee) => void
}) {
  const employeeLoad = useLoad<Employee>(
    () => api<Employee>(`/employees/${employeeId}`),
    [employeeId],
  )
  const salaryLoad = useLoad<SalaryStructure>(
    () => api<SalaryStructure>(`/employees/${employeeId}/salary-structure`),
    [employeeId],
  )
  const employee = employeeLoad.data

  return (
    <Drawer open onOpenChange={(open) => !open && onBack()}>
      <DrawerContent>
        <DrawerHeader>
          <DrawerTitle>{employee ? employee.name : 'Employee'}</DrawerTitle>
          {employee ? (
            <DrawerDescription>
              {employee.code} · {employee.designation ?? 'No designation'} ·{' '}
              {employee.status === 'active' ? 'Active' : 'Archived'}
            </DrawerDescription>
          ) : null}
        </DrawerHeader>
        <DrawerBody>
          <Stack>
            {employee ? (
              <Inline>
                <Avatar name={employee.name} />
                <StatusBadge
                  tone={employee.status === 'active' ? 'success' : 'neutral'}
                >
                  {employee.status === 'active' ? 'Active' : 'Archived'}
                </StatusBadge>
              </Inline>
            ) : null}
            {employeeLoad.error ? (
              <Alert tone="error" role="alert">
                {errorMessage(employeeLoad.error)}
              </Alert>
            ) : null}
            {employeeLoad.loading && !employee ? (
              <Stack aria-label="Loading employee">
                <Skeleton />
                <Skeleton />
                <Skeleton />
              </Stack>
            ) : null}
            {employee ? (
              <PageSection title="Profile">
                <Stack>
                  <SummaryTable>
                    <caption>Profile for {employee.name}</caption>
                    <tbody>
                      {(
                        [
                          ['Employee code', employee.code],
                          ['Phone', employee.phone],
                          ['Email', employee.email],
                          ['Joining date', employee.joining_date],
                          ['Department', employee.department],
                          ['Designation', employee.designation],
                          ['Salary basis', employee.salary_basis],
                          ['CNIC', employee.cnic],
                          ['Address', employee.address],
                          ['Bank details', employee.bank_details],
                          ['Emergency contact', employee.emergency_contact],
                        ] as [string, string | null][]
                      ).map(([label, value]) => (
                        <tr key={label}>
                          <th scope="row">{label}</th>
                          <td>{value ?? '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </SummaryTable>
                  <p>
                    <small>
                      Use Edit employee to change profile fields, or
                      Archive/Restore on the employees list to change status.
                      History is always preserved.
                    </small>
                  </p>
                </Stack>
              </PageSection>
            ) : null}
            <SalaryEditor
              company={company}
              employeeId={employeeId}
              structure={salaryLoad.data}
              loading={salaryLoad.loading}
              loadError={salaryLoad.error}
              onSaved={salaryLoad.reload}
            />
          </Stack>
        </DrawerBody>
        <DrawerFooter>
          <Button type="button" variant="secondary" onClick={onBack}>
            Back to employees
          </Button>
          {employee ? (
            <Button
              type="button"
              variant="primary"
              onClick={() => onEdit(employee)}
            >
              Edit employee
            </Button>
          ) : null}
        </DrawerFooter>
      </DrawerContent>
    </Drawer>
  )
}
