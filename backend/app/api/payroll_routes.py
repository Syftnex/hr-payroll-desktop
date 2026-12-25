"""Payroll-area router aggregation (formerly a ~1,575-line god module).

The handlers now live in logical modules, split without behaviour
change — same paths, methods, order, tags and auth dependencies:

- ``payroll_run_routes``: aggregator for ``payroll_draft_routes``
  (create/recompute/one-time) and ``payroll_finalize_routes``
  (finalize/adjustments/payment); compute/lifecycle logic lives in
  ``app.services.payroll_compute`` / ``payroll_lifecycle``.
- ``payslip_routes``: payslip PDF for one payroll line.
- ``report_routes``: CSV/PDF reports.
- ``backup_routes``: backup/scheduled/restore/export bundle.

``main`` keeps importing ``router`` from here, so the composition
root and the route table are unchanged. Names re-exported below are
the ones other code/tests referenced on the old module.
"""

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
