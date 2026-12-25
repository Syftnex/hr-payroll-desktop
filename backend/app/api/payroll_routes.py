"""Payroll-area router aggregation."""

from fastapi import APIRouter

from app.api.backup_routes import router as _backup_router
from app.api.payroll_run_routes import router as _payroll_run_router
from app.api.payslip_routes import router as _payslip_router
from app.api.report_routes import REPORTS, _csv_bytes, _report_data
from app.api.report_routes import router as _report_router
from app.db.compat import ensure_schema_columns

router = APIRouter()
router.include_router(_payroll_run_router)
router.include_router(_payslip_router)
router.include_router(_report_router)
router.include_router(_backup_router)

__all__ = [
    "REPORTS",
    "_csv_bytes",
    "_report_data",
    "ensure_schema_columns",
    "router",
]
