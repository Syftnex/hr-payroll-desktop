"""Payroll-run router aggregation (formerly an 852-line god module).

The handlers now live in logical modules, split without behaviour
change — same paths, methods, order, tags and auth dependencies:

- ``payroll_draft_routes``: list/create/get/recompute/one-time.
- ``payroll_finalize_routes``: atomic finalize, adjustments,
  payment marking.

Shared logic lives in services: line computation in
``app.services.payroll_compute``, run lookup / atomic draft claim /
payslip snapshots in ``app.services.payroll_lifecycle``.
``payroll_routes`` keeps importing ``router`` from here, so the
composition root and the route table are unchanged. Names
re-exported below are the ones other code/tests referenced on the
old module.
"""

from fastapi import APIRouter

from app.api.payroll_draft_routes import router as _draft_router
from app.api.payroll_finalize_routes import FinalizeIn, finalize_payroll
from app.api.payroll_finalize_routes import router as _finalize_router
from app.services.payroll_lifecycle import claim_draft_mutation as _claim_draft_mutation
from app.services.payroll_lifecycle import get_line as _get_line
from app.services.payroll_lifecycle import get_run as _get_run

router = APIRouter()
router.include_router(_draft_router)
router.include_router(_finalize_router)

__all__ = [
    "FinalizeIn",
    "_claim_draft_mutation",
    "_get_line",
    "_get_run",
    "finalize_payroll",
    "router",
]
