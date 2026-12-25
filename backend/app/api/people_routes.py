"""Employees, salary structures, attendance, leave.

Aggregator: the route modules below own the endpoints; this module keeps
the combined router (and the names other modules import) in one place.
Route registration order matches the original single-module order:
employees, then attendance, then leave.
"""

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
