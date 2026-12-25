"""Output schemas (response_model) for the main routes.

Standards require validated output as well as input: these models are
the wire contract, independent of the ORM, and FastAPI filters any
field not declared here out of responses.
"""

from pydantic import BaseModel


class OkOut(BaseModel):
    ok: bool = True


class CompanyOut(BaseModel):
    id: int
    name: str
    address: str | None = None
    phone: str | None = None
    email: str | None = None
    currency: str
    timezone: str
    working_days: list[int]
    unpaid_divisor_days: int
    auto_lock_minutes: int
    payroll_period: str
    unpaid_leave_day_count: str = "working"
    has_logo: bool = False
    logo_url: str | None = None


class UserOut(BaseModel):
    id: int
    username: str
    display_name: str
    role: str
    permissions: list[str] | None = None


class AuthOut(BaseModel):
    token: str
    user: UserOut
    company: CompanyOut | None = None
    # Setup-only data-directory outcome fields.
    data_dir: str | None = None
    data_dir_applies: str | None = None
    restart_required: bool | None = None
    existing_database_detected: bool | None = None
    data_copied_to_chosen_dir: bool | None = None


class MeOut(BaseModel):
    user: UserOut
    company: CompanyOut | None = None


class SetupStatusOut(BaseModel):
    setup_complete: bool
    company_name: str | None = None
    data_dir: str | None = None
    configured_data_dir: str | None = None
    restart_required: bool = False


class EmployeeOut(BaseModel):
    id: int
    code: str
    name: str
    phone: str | None = None
    email: str | None = None
    joining_date: str | None = None
    department: str | None = None
    designation: str | None = None
    status: str
    salary_basis: str
    cnic: str | None = None
    address: str | None = None
    bank_details: str | None = None
    emergency_contact: str | None = None


class EmployeeListOut(BaseModel):
    items: list[EmployeeOut]
    active_count: int
    limit: int
    total: int | None = None


class SalaryComponentOut(BaseModel):
    name: str
    kind: str
    amount_minor: int


class SalaryStructureOut(BaseModel):
    employee_id: int
    basic_minor: int
    components: list[SalaryComponentOut]


class HolidayOut(BaseModel):
    id: int
    date: str
    name: str


class HolidayListOut(BaseModel):
    items: list[HolidayOut]
    total: int | None = None


class LeaveCategoryOut(BaseModel):
    id: int
    name: str
    is_paid: bool


class LeaveCategoryListOut(BaseModel):
    items: list[LeaveCategoryOut]
    total: int | None = None


class LeaveOut(BaseModel):
    id: int
    employee_id: int
    employee_name: str | None = None
    category_id: int
    category_name: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    days: float
    status: str
    notes: str | None = None


class LeaveListOut(BaseModel):
    items: list[LeaveOut]
    total: int | None = None


class PayrollTotalsOut(BaseModel):
    gross_minor: int
    deductions_minor: int
    net_minor: int
    adjustments_minor: int


class PayrollLineOut(BaseModel):
    id: int
    employee_id: int
    employee_name: str
    code: str
    basic_minor: int
    gross_minor: int
    deductions_minor: int
    net_minor: int
    unpaid_days: float
    components: list[SalaryComponentOut] = []
    paid_status: str
    paid_date: str | None = None
    payment_reference: str | None = None


class PayrollAdjustmentOut(BaseModel):
    id: int
    line_id: int
    description: str
    amount_minor: int
    created_at: str | None = None


class PayrollRunOut(BaseModel):
    id: int
    month: str
    status: str
    currency: str
    unpaid_divisor_days: int
    unpaid_leave_day_count: str = "working"
    warnings: list[str] = []
    totals: PayrollTotalsOut
    created_at: str | None = None
    finalized_at: str | None = None
    lines: list[PayrollLineOut] | None = None
    adjustments: list[PayrollAdjustmentOut] | None = None


class PayrollListOut(BaseModel):
    items: list[PayrollRunOut]
    total: int | None = None


class UserListOut(BaseModel):
    items: list[UserOut]
    total: int | None = None


class LatestPayrollOut(BaseModel):
    month: str
    status: str
    currency: str
    net_minor: int | None = None


class DashboardOut(BaseModel):
    active_employees: int
    employee_limit: int
    present_today: int
    on_leave_today: int
    pending_leave: int
    latest_payroll: LatestPayrollOut | None = None
    setup_complete: bool
    last_backup_at: str | None = None
    backup_due: bool = False
    due_after_days: int = 7
    days_since_backup: int | None = None
    scheduled_enabled: bool = True
    destination_configured: bool = False


class NotificationOut(BaseModel):
    id: int
    kind: str
    title: str
    body: str | None = None
    view: str
    entity_type: str | None = None
    entity_id: int | None = None
    read: bool
    read_at: str | None = None
    created_at: str


class NotificationListOut(BaseModel):
    items: list[NotificationOut]
    unread_count: int


class ImportOut(BaseModel):
    imported: int
    rejected: int
    partial: bool
    errors: list[dict[str, object]]


class BackupStatusOut(BaseModel):
    last_backup_at: str | None = None
    backup_due: bool
    due_after_days: int
    days_since_backup: int | None = None
    scheduled_enabled: bool
    destination_configured: bool


class BackupConfigOut(BaseModel):
    interval_days: int
    destination_dir: str | None = None
    enabled: bool
