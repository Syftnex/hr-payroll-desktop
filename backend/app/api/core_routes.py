"""Core-area router aggregation."""

from fastapi import APIRouter

from app.api.auth_routes import router as _auth_router
from app.api.company_logo_routes import router as _company_logo_router
from app.api.company_routes import router as _company_router
from app.api.dashboard_routes import router as _dashboard_router
from app.api.settings_routes import router as _settings_router
from app.api.setup_routes import router as _setup_router

router = APIRouter()
router.include_router(_setup_router)
router.include_router(_auth_router)
router.include_router(_company_router)
router.include_router(_dashboard_router)
router.include_router(_settings_router)
router.include_router(_company_logo_router)

__all__ = ["router"]
