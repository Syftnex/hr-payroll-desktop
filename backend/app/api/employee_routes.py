"""Employees and salary structures."""

import csv
import io
import re
from datetime import date
from typing import (
    Annotated,
    Literal,
)

from fastapi import (
    APIRouter,
    Depends,
    File,
    Query,
    Response,
    UploadFile,
)
from pydantic import Field
from sqlalchemy import (
    func,
    or_,
    select,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import (
    MAX_MINOR,
    ApiModel,
    DomainError,
    LimitParam,
    OffsetParam,
    SessionDep,
    active_employee_count,
    can_view_sensitive_employee_fields,
    company_today,
    conflict,
    employee_dict,
    ensure_permission,
    get_current_user,
    require_permission,
)
from app.api.people_common import (
    EMPLOYEE_FIELDS,
    _employee_payload,
    _get_employee,
    csv_safe_cell,
)
from app.api.schemas import (
    EmployeeListOut,
    EmployeeOut,
    ImportOut,
    SalaryStructureOut,
)
from app.db.models import (
    EMPLOYEE_LIMIT,
    Employee,
    SalaryComponent,
    SalaryStructure,
    User,
)
from app.services.audit import record_audit
from app.services.notifications import notify_employee_limit_if_reached

# Router-level authentication: a new route here is authenticated by
# default (default deny), not by remembering a per-route dependency.
router = APIRouter(
    prefix="/api", tags=["people"], dependencies=[Depends(get_current_user)]
)


def _limit_error() -> DomainError:
    return DomainError(
        409,
        "employee_limit_reached",
        f"Free HR Payroll limit of {EMPLOYEE_LIMIT} active employees reached. "
        "Archive an employee or upgrade to add more; existing records stay "
        "fully accessible.",
    )


def _next_code(session: Session) -> str:
    count = session.scalar(select(func.count(Employee.id))) or 0
    while True:
        count += 1
        code = f"EMP-{count:03d}"
        if not session.scalar(select(Employee).where(Employee.code == code)):
            return code


class EmployeeIn(ApiModel):
    # Code charset keeps it safe in filenames/headers (payslip download).
    code: str | None = Field(
        default=None, max_length=50, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$"
    )
    name: str = Field(min_length=1, max_length=200)
    phone: str | None = Field(default=None, max_length=50)
    email: str | None = Field(default=None, max_length=200)
    joining_date: date | None = None
    department: str | None = Field(default=None, max_length=200)
    designation: str | None = Field(default=None, max_length=200)
    status: Literal["active", "archived"] = "active"
    salary_basis: Literal["monthly"] = "monthly"
    cnic: str | None = Field(default=None, max_length=50)
    address: str | None = Field(default=None, max_length=500)
    bank_details: str | None = Field(default=None, max_length=500)
    emergency_contact: str | None = Field(default=None, max_length=300)


def _validate_salary_basis(basis: str) -> str:
    if basis != "monthly":
        raise DomainError(
            422, "invalid_salary_basis", "Only monthly salary basis is supported in v1"
        )
    return basis


def _validate_status(status: str) -> str:
    if status not in ("active", "archived"):
        raise DomainError(422, "invalid_status", "status must be active or archived")
    return status


@router.get("/employees/export.csv")
def export_employees(
    user: Annotated[User, Depends(require_permission("employees.export"))],
    session: SessionDep,
) -> Response:
    rows = session.scalars(select(Employee).order_by(Employee.code)).all()
    record_audit(
        session,
        user,
        action="employee.export",
        entity_type="employee",
        summary=f"Employee register exported as CSV ({len(rows)} employee(s))",
    )
    session.commit()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(EMPLOYEE_FIELDS)
    include_sensitive = can_view_sensitive_employee_fields(session, user)
    for emp in rows:
        data = employee_dict(emp, include_sensitive=include_sensitive)
        writer.writerow([csv_safe_cell(data[f] or "") for f in EMPLOYEE_FIELDS])
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition": "attachment; filename=employees.csv",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@router.post("/employees/import", response_model=ImportOut)
async def import_employees(
    file: Annotated[UploadFile, File()],
    user: Annotated[User, Depends(require_permission("employees.import"))],
    session: SessionDep,
) -> dict:
    """Partial import with a per-row report.

    Every row is validated with the same rules as the create API
    (code charset, field lengths, status, salary basis, joining
    date, email shape, duplicate codes, active limit). Valid rows
    are inserted in one transaction (each in its own savepoint, so
    a database-level rejection is reported for that row instead of
    poisoning the batch); invalid rows are rejected and reported.
    The response states imported/rejected counts and whether the
    import was partial — never a silent half-import.
    """
    raw = await file.read(2_000_001)
    if len(raw) > 2_000_000:
        raise DomainError(422, "file_too_large", "CSV file is too large (max 2 MB)")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DomainError(422, "invalid_csv", "CSV must be UTF-8 text") from exc
    if "\x00" in text:
        raise DomainError(422, "invalid_csv", "CSV contains NUL bytes")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or "name" not in reader.fieldnames:
        raise DomainError(422, "invalid_csv", "CSV must have a header with 'name'")
    unknown = [name for name in reader.fieldnames if name not in EMPLOYEE_FIELDS]
    if unknown:
        raise DomainError(
            422,
            "invalid_csv",
            f"Unknown CSV column(s): {', '.join(sorted(set(unknown)))}",
        )
    if len(reader.fieldnames) != len(set(reader.fieldnames)):
        raise DomainError(422, "invalid_csv", "CSV header has duplicate columns")
    imported = 0
    active_before = active_employee_count(session)
    errors: list[dict[str, object]] = []
    seen_codes: set[str] = set()
    row_number = 1
    try:
        for row in reader:
            row_number += 1
            if row_number > 10_001:
                errors.append(
                    {"row": row_number, "error": "row limit of 10000 exceeded"}
                )
                break
            try:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError("row has the wrong number of columns")
                name = (row.get("name") or "").strip()
                if not name:
                    raise ValueError("name is required")
                if len(name) > 200:
                    raise ValueError("name is too long (max 200 characters)")
                for field_name, limit in (
                    ("code", 50),
                    ("phone", 50),
                    ("email", 200),
                    ("department", 200),
                    ("designation", 200),
                    ("cnic", 50),
                    ("address", 500),
                    ("bank_details", 500),
                    ("emergency_contact", 300),
                ):
                    if len((row.get(field_name) or "").strip()) > limit:
                        raise ValueError(
                            f"{field_name} is too long (max {limit} characters)"
                        )
                code_value = (row.get("code") or "").strip()
                if code_value and not _CODE_RE.match(code_value):
                    raise ValueError(
                        "code may only contain letters, digits, '.', '_' and '-'"
                    )
                email = (row.get("email") or "").strip()
                if email and not _EMAIL_RE.match(email):
                    raise ValueError("email is not a valid email address")
                status = _validate_status(
                    (row.get("status") or "active").strip() or "active"
                )
                if (
                    status == "active"
                    and active_employee_count(session) >= EMPLOYEE_LIMIT
                ):
                    raise ValueError(
                        f"active employee limit of {EMPLOYEE_LIMIT} reached"
                    )
                code = code_value or _next_code(session)
                if code in seen_codes or session.scalar(
                    select(Employee).where(Employee.code == code)
                ):
                    raise ValueError(f"duplicate employee code {code}")
                joining = (row.get("joining_date") or "").strip()
                try:
                    joining_date = date.fromisoformat(joining) if joining else None
                except ValueError as exc:
                    raise ValueError("joining_date must be YYYY-MM-DD") from exc
                emp = Employee(
                    code=code,
                    name=name,
                    phone=(row.get("phone") or "").strip() or None,
                    email=email or None,
                    joining_date=joining_date,
                    department=(row.get("department") or "").strip() or None,
                    designation=(row.get("designation") or "").strip() or None,
                    status=status,
                    salary_basis=_validate_salary_basis(
                        (row.get("salary_basis") or "monthly").strip() or "monthly"
                    ),
                    cnic=(row.get("cnic") or "").strip() or None,
                    address=(row.get("address") or "").strip() or None,
                    bank_details=(row.get("bank_details") or "").strip() or None,
                    emergency_contact=(
                        (row.get("emergency_contact") or "").strip() or None
                    ),
                )
                # Savepoint per row: a DB-level failure rejects this
                # row only; valid rows commit together at the end.
                with session.begin_nested():
                    session.add(emp)
                    session.flush()
                seen_codes.add(code)
                imported += 1
            except IntegrityError:
                errors.append(
                    {"row": row_number, "error": "row conflicts with existing data"}
                )
            except (ValueError, DomainError) as exc:
                detail = exc.detail if isinstance(exc, DomainError) else str(exc)
                errors.append({"row": row_number, "error": detail})
    except csv.Error as exc:
        errors.append({"row": row_number + 1, "error": f"malformed CSV: {exc}"})
    notify_employee_limit_if_reached(session, active_before)
    record_audit(
        session,
        user,
        action="employee.import",
        entity_type="employee",
        summary=(
            f"Employee CSV import finished: {imported} imported, "
            f"{len(errors)} row(s) rejected"
        ),
    )
    session.commit()
    return {
        "imported": imported,
        "rejected": len(errors),
        "partial": bool(errors and imported),
        "errors": errors,
    }


@router.get("/employees", response_model=EmployeeListOut)
def list_employees(
    user: Annotated[User, Depends(require_permission("employees.view"))],
    session: SessionDep,
    search: Annotated[str, Query(max_length=200)] = "",
    status: Annotated[str, Query()] = "active",
    limit: LimitParam = 500,
    offset: OffsetParam = 0,
) -> dict:
    stmt = select(Employee)
    if status in ("active", "archived"):
        stmt = stmt.where(Employee.status == status)
    elif status != "all":
        raise DomainError(422, "invalid_status", "status must be active/archived/all")
    if search.strip():
        escaped = (
            search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        )
        pattern = f"%{escaped}%"
        stmt = stmt.where(
            or_(
                Employee.name.ilike(pattern, escape="\\"),
                Employee.code.ilike(pattern, escape="\\"),
                Employee.department.ilike(pattern, escape="\\"),
                Employee.designation.ilike(pattern, escape="\\"),
            )
        )
    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = session.scalars(
        stmt.order_by(Employee.name, Employee.id).limit(limit).offset(offset)
    ).all()
    return {
        "items": [_employee_payload(session, user, e) for e in rows],
        "active_count": active_employee_count(session),
        "limit": EMPLOYEE_LIMIT,
        "total": total,
    }


@router.post("/employees", status_code=201, response_model=EmployeeOut)
def create_employee(
    body: EmployeeIn,
    user: Annotated[User, Depends(require_permission("employees.create"))],
    session: SessionDep,
) -> dict:
    if not body.name.strip():
        raise DomainError(422, "validation_error", "Employee name must not be blank")
    if body.status == "active" and active_employee_count(session) >= EMPLOYEE_LIMIT:
        raise _limit_error()
    code = (body.code or "").strip() or _next_code(session)
    if session.scalar(select(Employee).where(Employee.code == code)):
        raise conflict(f"Employee code {code} already exists", "duplicate_code")
    active_before = active_employee_count(session)
    emp = Employee(**{**body.model_dump(), "code": code, "name": body.name.strip()})
    session.add(emp)
    session.flush()
    notify_employee_limit_if_reached(session, active_before)
    record_audit(
        session,
        user,
        action="employee.create",
        entity_type="employee",
        entity_id=emp.id,
        summary=f"Employee {emp.name} ({emp.code}) created as {emp.status}",
    )
    session.commit()
    return _employee_payload(session, user, emp)


@router.get("/employees/{employee_id}", response_model=EmployeeOut)
def get_employee(
    employee_id: int,
    user: Annotated[User, Depends(require_permission("employees.view"))],
    session: SessionDep,
) -> dict:
    return _employee_payload(session, user, _get_employee(session, employee_id))


@router.put("/employees/{employee_id}", response_model=EmployeeOut)
def update_employee(
    employee_id: int,
    body: EmployeeIn,
    user: Annotated[User, Depends(require_permission("employees.edit"))],
    session: SessionDep,
) -> dict:
    emp = _get_employee(session, employee_id)
    if not body.name.strip():
        raise DomainError(422, "validation_error", "Employee name must not be blank")
    if body.status != emp.status:
        # Archiving/restoring through the edit form needs the same
        # capability as the dedicated archive/restore actions.
        ensure_permission(session, user, "employees.archive")
    if (
        emp.status != "active"
        and body.status == "active"
        and active_employee_count(session) >= EMPLOYEE_LIMIT
    ):
        raise _limit_error()
    code = (body.code or "").strip() or emp.code
    clash = session.scalar(
        select(Employee).where(Employee.code == code, Employee.id != employee_id)
    )
    if clash:
        raise conflict(f"Employee code {code} already exists", "duplicate_code")
    active_before = active_employee_count(session)
    previous_status = emp.status
    for key, value in {
        **body.model_dump(),
        "code": code,
        "name": body.name.strip(),
    }.items():
        setattr(emp, key, value)
    if previous_status != "archived" and emp.status == "archived":
        emp.archived_date = company_today(session)
    elif emp.status == "active":
        emp.archived_date = None
    session.flush()
    notify_employee_limit_if_reached(session, active_before)
    record_audit(
        session,
        user,
        action="employee.update",
        entity_type="employee",
        entity_id=emp.id,
        summary=f"Employee {emp.name} ({emp.code}) updated",
    )
    session.commit()
    return _employee_payload(session, user, emp)


@router.post("/employees/{employee_id}/archive", response_model=EmployeeOut)
def archive_employee(
    employee_id: int,
    user: Annotated[User, Depends(require_permission("employees.archive"))],
    session: SessionDep,
) -> dict:
    emp = _get_employee(session, employee_id)
    if emp.status != "archived":
        emp.archived_date = company_today(session)
    emp.status = "archived"
    record_audit(
        session,
        user,
        action="employee.archive",
        entity_type="employee",
        entity_id=emp.id,
        summary=f"Employee {emp.name} ({emp.code}) archived",
    )
    session.commit()
    return _employee_payload(session, user, emp)


@router.post("/employees/{employee_id}/restore", response_model=EmployeeOut)
def restore_employee(
    employee_id: int,
    user: Annotated[User, Depends(require_permission("employees.archive"))],
    session: SessionDep,
) -> dict:
    emp = _get_employee(session, employee_id)
    active_before = active_employee_count(session)
    if emp.status != "active" and active_before >= EMPLOYEE_LIMIT:
        raise _limit_error()
    emp.status = "active"
    emp.archived_date = None
    session.flush()
    notify_employee_limit_if_reached(session, active_before)
    record_audit(
        session,
        user,
        action="employee.restore",
        entity_type="employee",
        entity_id=emp.id,
        summary=f"Employee {emp.name} ({emp.code}) restored as active",
    )
    session.commit()
    return _employee_payload(session, user, emp)


class ComponentIn(ApiModel):
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["earning", "deduction"]
    amount_minor: int = Field(ge=0, le=MAX_MINOR)


class SalaryIn(ApiModel):
    basic_minor: int = Field(ge=0, le=MAX_MINOR)
    components: list[ComponentIn] = Field(default=[], max_length=100)


@router.get(
    "/employees/{employee_id}/salary-structure", response_model=SalaryStructureOut
)
def get_salary(
    employee_id: int,
    user: Annotated[User, Depends(require_permission("employees.salary_view"))],
    session: SessionDep,
) -> dict:
    _get_employee(session, employee_id)
    structure = session.scalar(
        select(SalaryStructure).where(SalaryStructure.employee_id == employee_id)
    )
    if structure is None:
        return {"employee_id": employee_id, "basic_minor": 0, "components": []}
    return {
        "employee_id": employee_id,
        "basic_minor": structure.basic_minor,
        "components": [
            {"name": c.name, "kind": c.kind, "amount_minor": c.amount_minor}
            for c in structure.components
        ],
    }


@router.put(
    "/employees/{employee_id}/salary-structure", response_model=SalaryStructureOut
)
def put_salary(
    employee_id: int,
    body: SalaryIn,
    user: Annotated[User, Depends(require_permission("employees.salary_edit"))],
    session: SessionDep,
) -> dict:
    employee = _get_employee(session, employee_id)
    if any(not comp.name.strip() for comp in body.components):
        raise DomainError(422, "validation_error", "Component name must not be blank")
    structure = session.scalar(
        select(SalaryStructure).where(SalaryStructure.employee_id == employee_id)
    )
    if structure is None:
        structure = SalaryStructure(employee_id=employee_id, basic_minor=0)
        session.add(structure)
        session.flush()
    structure.basic_minor = body.basic_minor
    structure.components = [
        SalaryComponent(name=c.name.strip(), kind=c.kind, amount_minor=c.amount_minor)
        for c in body.components
    ]
    record_audit(
        session,
        user,
        action="employee.salary_update",
        entity_type="employee",
        entity_id=employee_id,
        summary=(
            f"Salary structure updated for {employee.name} ({employee.code}) "
            f"with {len(body.components)} component(s)"
        ),
    )
    session.commit()
    return {
        "employee_id": employee_id,
        "basic_minor": structure.basic_minor,
        "components": [
            {"name": c.name, "kind": c.kind, "amount_minor": c.amount_minor}
            for c in structure.components
        ],
    }
