"""ORM models. Money is integer minor units; dates are local calendar dates."""

import json
from datetime import UTC, date, datetime
from typing import cast

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.encrypted_types import EncryptedInt, EncryptedText
from app.db.session import Base

EMPLOYEE_LIMIT = 10


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Company(Base):
    __tablename__ = "companies"
    __table_args__ = (
        CheckConstraint(
            "unpaid_leave_day_count IN ('working','calendar')",
            name="ck_company_unpaid_leave_day_count",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    address: Mapped[str | None] = mapped_column(
        EncryptedText("companies.address"), nullable=True
    )
    phone: Mapped[str | None] = mapped_column(
        EncryptedText("companies.phone"), nullable=True
    )
    email: Mapped[str | None] = mapped_column(
        EncryptedText("companies.email"), nullable=True
    )
    currency: Mapped[str] = mapped_column(String(10), default="PKR")
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Karachi")
    working_days_json: Mapped[str] = mapped_column(Text, default="[1,2,3,4,5]")
    unpaid_divisor_days: Mapped[int] = mapped_column(Integer, default=30)
    auto_lock_minutes: Mapped[int] = mapped_column(Integer, default=15)
    # optional logo stored under data/files (relative path).
    logo_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    logo_content_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    payroll_period: Mapped[str] = mapped_column(String(20), default="monthly")
    # How unpaid-leave days are counted for deduction: "working"
    # (company working days, excluding holidays; the default, matching
    # leave creation) or "calendar" (every calendar day).
    unpaid_leave_day_count: Mapped[str] = mapped_column(
        String(20), default="working", server_default="working"
    )

    @property
    def working_days(self) -> list[int]:
        # Setter below is the only writer: always a JSON list[int].
        return cast(list[int], json.loads(self.working_days_json or "[]"))

    @working_days.setter
    def working_days(self, value: list[int]) -> None:
        self.working_days_json = json.dumps(value)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(300))
    role: Mapped[str] = mapped_column(String(50), default="admin")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SessionToken(Base):
    __tablename__ = "session_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    # Last authenticated use; backend idle auto-lock compares this
    # against the company auto_lock_minutes setting.
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Employee(Base):
    __tablename__ = "employees"
    __table_args__ = (
        CheckConstraint("status IN ('active','archived')", name="ck_employee_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(
        EncryptedText("employees.phone"), nullable=True
    )
    email: Mapped[str | None] = mapped_column(
        EncryptedText("employees.email"), nullable=True
    )
    joining_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    department: Mapped[str | None] = mapped_column(String(200), nullable=True)
    designation: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    # Date the employee was archived (last working day for payroll
    # pro-rata); NULL while active or for records created/imported
    # already archived (leaving date unknown).
    archived_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    salary_basis: Mapped[str] = mapped_column(String(50), default="monthly")
    cnic: Mapped[str | None] = mapped_column(
        EncryptedText("employees.cnic"), nullable=True
    )
    address: Mapped[str | None] = mapped_column(
        EncryptedText("employees.address"), nullable=True
    )
    bank_details: Mapped[str | None] = mapped_column(
        EncryptedText("employees.bank_details"), nullable=True
    )
    emergency_contact: Mapped[str | None] = mapped_column(
        EncryptedText("employees.emergency_contact"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SalaryStructure(Base):
    __tablename__ = "salary_structures"
    __table_args__ = (
        CheckConstraint("basic_minor >= 0", name="ck_salary_basic_nonneg"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), unique=True
    )
    basic_minor: Mapped[int] = mapped_column(
        EncryptedInt("salary_structures.basic_minor"), default=0
    )
    components: Mapped[list["SalaryComponent"]] = relationship(
        back_populates="structure", cascade="all, delete-orphan"
    )


class SalaryComponent(Base):
    __tablename__ = "salary_components"
    __table_args__ = (
        CheckConstraint("kind IN ('earning','deduction')", name="ck_salary_comp_kind"),
        CheckConstraint("amount_minor >= 0", name="ck_salary_comp_nonneg"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    structure_id: Mapped[int] = mapped_column(
        ForeignKey("salary_structures.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20))
    amount_minor: Mapped[int] = mapped_column(
        EncryptedInt("salary_components.amount_minor")
    )
    structure: Mapped[SalaryStructure] = relationship(back_populates="components")


class Attendance(Base):
    __tablename__ = "attendance"
    __table_args__ = (
        UniqueConstraint("employee_id", "date", name="uq_attendance_employee_date"),
        CheckConstraint(
            "status IN ('present','absent','half_day','leave','holiday')",
            name="ck_attendance_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), index=True
    )
    date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(
        EncryptedText("attendance.note"), nullable=True
    )


class AttendanceAudit(Base):
    __tablename__ = "attendance_audit"

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), index=True
    )
    date: Mapped[date] = mapped_column(Date)
    old_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    new_status: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(
        EncryptedText("attendance_audit.reason"), nullable=True
    )
    actor: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Holiday(Base):
    __tablename__ = "holidays"

    id: Mapped[int] = mapped_column(primary_key=True)
    date: Mapped[date] = mapped_column(Date, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))


class LeaveCategory(Base):
    __tablename__ = "leave_categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    is_paid: Mapped[bool] = mapped_column(Boolean, default=True)


class LeaveRequest(Base):
    __tablename__ = "leave_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','approved','rejected')", name="ck_leave_status"
        ),
        CheckConstraint("end_date >= start_date", name="ck_leave_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), index=True
    )
    category_id: Mapped[int] = mapped_column(ForeignKey("leave_categories.id"))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    days: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    notes: Mapped[str | None] = mapped_column(
        EncryptedText("leave_requests.notes"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PayrollRun(Base):
    __tablename__ = "payroll_runs"
    __table_args__ = (
        CheckConstraint("status IN ('draft','finalized')", name="ck_payroll_status"),
        CheckConstraint("unpaid_divisor_days > 0", name="ck_payroll_divisor"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    month: Mapped[str] = mapped_column(String(7), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    # Currency snapshot at run creation; later company currency changes
    # must not rewrite finalized payroll records.
    currency: Mapped[str] = mapped_column(String(10), default="PKR")
    unpaid_divisor_days: Mapped[int] = mapped_column(Integer, default=30)
    # Day-count mode snapshot from company settings at run creation.
    unpaid_leave_day_count: Mapped[str] = mapped_column(
        String(20), default="working", server_default="working"
    )
    # Company snapshot taken at finalization for payslips; NULL on
    # drafts and on runs finalized before snapshots existed.
    company_name_snapshot: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )
    company_contact_snapshot: Mapped[str | None] = mapped_column(
        EncryptedText("payroll_runs.company_contact_snapshot"), nullable=True
    )
    company_logo_snapshot_path: Mapped[str | None] = mapped_column(
        String(500), nullable=True
    )
    # Optimistic-locking version: bumped by draft mutations and by
    # the atomic finalize claim (conditional UPDATE ... WHERE
    # status='draft' AND version=:expected).
    version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Hash of inputs the draft was computed from; mismatch at
    # finalize means recompute is mandatory. NULL = outdated.
    inputs_fingerprint: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    warnings_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    lines: Mapped[list["PayrollLine"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )
    adjustments: Mapped[list["PayrollAdjustment"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )

    @property
    def warnings(self) -> list[str]:
        # Setter below is the only writer: always a JSON list[str].
        return cast(list[str], json.loads(self.warnings_json or "[]"))

    @warnings.setter
    def warnings(self, value: list[str]) -> None:
        self.warnings_json = json.dumps(value)


class PayrollLine(Base):
    __tablename__ = "payroll_lines"
    __table_args__ = (
        UniqueConstraint("run_id", "employee_id", name="uq_payroll_line_employee"),
        CheckConstraint(
            "paid_status IN ('paid','unpaid')", name="ck_payroll_paid_status"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("payroll_runs.id", ondelete="CASCADE"), index=True
    )
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"))
    employee_name: Mapped[str] = mapped_column(String(200))
    code: Mapped[str] = mapped_column(String(50))
    # Payslip snapshots taken at finalization; later employee edits
    # must not rewrite a finalized payslip.
    department_snapshot: Mapped[str | None] = mapped_column(String(200), nullable=True)
    designation_snapshot: Mapped[str | None] = mapped_column(String(200), nullable=True)
    bank_details_snapshot: Mapped[str | None] = mapped_column(
        EncryptedText("payroll_lines.bank_details_snapshot"), nullable=True
    )
    joining_date_snapshot: Mapped[date | None] = mapped_column(Date, nullable=True)
    basic_minor: Mapped[int] = mapped_column(
        EncryptedInt("payroll_lines.basic_minor"), default=0
    )
    gross_minor: Mapped[int] = mapped_column(
        EncryptedInt("payroll_lines.gross_minor"), default=0
    )
    deductions_minor: Mapped[int] = mapped_column(
        EncryptedInt("payroll_lines.deductions_minor"), default=0
    )
    net_minor: Mapped[int] = mapped_column(
        EncryptedInt("payroll_lines.net_minor"), default=0
    )
    unpaid_days: Mapped[float] = mapped_column(Float, default=0.0)
    paid_status: Mapped[str] = mapped_column(String(20), default="unpaid")
    paid_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    payment_reference: Mapped[str | None] = mapped_column(
        EncryptedText("payroll_lines.payment_reference"), nullable=True
    )
    run: Mapped[PayrollRun] = relationship(back_populates="lines")
    components: Mapped[list["PayrollLineComponent"]] = relationship(
        back_populates="line", cascade="all, delete-orphan"
    )


class PayrollLineComponent(Base):
    __tablename__ = "payroll_line_components"
    __table_args__ = (
        CheckConstraint("kind IN ('earning','deduction')", name="ck_payroll_comp_kind"),
        CheckConstraint("amount_minor >= 0", name="ck_payroll_comp_nonneg"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    line_id: Mapped[int] = mapped_column(
        ForeignKey("payroll_lines.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20))
    amount_minor: Mapped[int] = mapped_column(
        EncryptedInt("payroll_line_components.amount_minor")
    )
    is_one_time: Mapped[bool] = mapped_column(Boolean, default=False)
    line: Mapped[PayrollLine] = relationship(back_populates="components")


class PayrollAdjustment(Base):
    __tablename__ = "payroll_adjustments"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("payroll_runs.id", ondelete="CASCADE"), index=True
    )
    line_id: Mapped[int] = mapped_column(ForeignKey("payroll_lines.id"))
    description: Mapped[str] = mapped_column(
        EncryptedText("payroll_adjustments.description")
    )
    amount_minor: Mapped[int] = mapped_column(
        EncryptedInt("payroll_adjustments.amount_minor")
    )  # signed
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    run: Mapped[PayrollRun] = relationship(back_populates="adjustments")


class AppMeta(Base):
    """Key/value installation metadata (e.g. last_backup_at, FR-DATA-003)."""

    __tablename__ = "app_meta"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class RolePermission(Base):
    """Stored permission override for a role.

    Only deviations from the catalog defaults in
    ``app.services.permissions`` are stored; deleting a row restores
    the default. Locked core cells never get a row (the API rejects
    changes to them), so an administrator cannot lock the installation
    out of user/role management, restore, or updates.
    """

    __tablename__ = "role_permissions"
    __table_args__ = (
        UniqueConstraint("role", "capability_id", name="uq_role_permission"),
        CheckConstraint("role IN ('admin','operator')", name="ck_role_permission_role"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    role: Mapped[str] = mapped_column(String(50), index=True)
    capability_id: Mapped[str] = mapped_column(String(100), index=True)
    enabled: Mapped[bool] = mapped_column(Boolean)
    updated_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )


class AuditLog(Base):
    """Append-only audit trail (actor, action, entity, summary, UTC).

    Actor username/role are snapshotted so entries survive user
    deletion (``actor_id`` then becomes NULL). Summaries must never
    contain passwords, passphrases, CNIC/bank details, or other
    secrets — callers pass a plain-language description only.
    """

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actor_username: Mapped[str] = mapped_column(String(100), index=True)
    actor_role: Mapped[str | None] = mapped_column(String(50), nullable=True)
    action: Mapped[str] = mapped_column(String(100), index=True)
    entity_type: Mapped[str] = mapped_column(String(50), index=True)
    entity_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    summary: Mapped[str] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class Notification(Base):
    """In-app notification, fanned out one row per user at creation so
    read/unread state is per user (admin and operator differ). ``view``
    is the frontend page a click navigates to; ``dedupe_key`` (unique
    per user) stops state-derived events such as backup-due from
    re-notifying while the same condition holds."""

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("user_id", "dedupe_key", name="uq_notification_user_dedupe"),
        CheckConstraint(
            "view IN ('dashboard','employees','attendance','leave',"
            "'payroll','reports','settings')",
            name="ck_notification_view",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(50), index=True)
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    view: Mapped[str] = mapped_column(String(50), default="dashboard")
    entity_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dedupe_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class IdempotencyKey(Base):
    """Stored response for a retriable mutation (Idempotency-Key).

    Scoped to (user, endpoint scope, key); a replay with the same
    request body returns the stored response instead of re-executing,
    and the same key with a different body is a conflict.
    """

    __tablename__ = "idempotency_keys"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "scope", "key", name="uq_idempotency_user_scope_key"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    scope: Mapped[str] = mapped_column(String(200), index=True)
    key: Mapped[str] = mapped_column(String(200))
    request_hash: Mapped[str] = mapped_column(String(64))
    response_json: Mapped[str] = mapped_column(Text)
    status_code: Mapped[int] = mapped_column(Integer, default=200)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LoginAttempt(Base):
    """One failed sign-in attempt, for persistent login throttling.

    Stored in the database (not process memory) so restarting the
    backend does not reset the lockout, and counted both per
    username and globally so rotating usernames does not bypass it.
    Expired rows are deleted on each login attempt. Only failures
    are recorded; a successful sign-in clears that username's rows.
    """

    __tablename__ = "login_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    username_key: Mapped[str] = mapped_column(String(100), index=True)
    attempted_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
