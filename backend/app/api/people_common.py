"""Shared employee helpers for the people route modules."""

from sqlalchemy.orm import Session

from app.api.deps import (
    can_view_sensitive_employee_fields,
    employee_dict,
    not_found,
)
from app.db.models import (
    Employee,
    User,
)

EMPLOYEE_FIELDS = [
    "code",
    "name",
    "phone",
    "email",
    "joining_date",
    "department",
    "designation",
    "status",
    "salary_basis",
    "cnic",
    "address",
    "bank_details",
    "emergency_contact",
]


ATTENDANCE_STATUSES = {"present", "absent", "half_day", "leave", "holiday"}


def _employee_payload(session: Session, user: User, emp: Employee) -> dict:
    return employee_dict(
        emp,
        include_sensitive=can_view_sensitive_employee_fields(session, user),
    )


def _get_employee(session: Session, employee_id: int) -> Employee:
    emp = session.get(Employee, employee_id)
    if emp is None:
        raise not_found("Employee")
    return emp


def csv_safe_cell(value: object) -> object:
    """Neutralise spreadsheet formula injection in exported CSV cells."""
    if isinstance(value, str) and value[:1] in (
        "=",
        "+",
        "-",
        "@",
        "\t",
        "\r",
        "|",
        "%",
    ):
        return "'" + value
    return value
