"""Employees, salary structures, attendance, leave."""

from fastapi import APIRouter

from app.api.attendance_routes import router as attendance_router
from app.api.employee_routes import router as employee_router
from app.api.leave_routes import router as leave_router
from app.api.people_common import EMPLOYEE_FIELDS, csv_safe_cell

router = APIRouter()
router.include_router(employee_router)
router.include_router(attendance_router)
router.include_router(leave_router)

__all__ = ["EMPLOYEE_FIELDS", "csv_safe_cell", "router"]
