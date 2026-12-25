"""Core-area router aggregation (formerly an 825-line god module).

The handlers now live in logical modules, split without behaviour
change — same paths, methods, order, tags and auth dependencies:

- ``setup_routes``: first-run setup and data-directory choice.
- ``auth_routes``: login (persistent throttling), logout, me.
- ``company_routes``: company profile/settings.
- ``dashboard_routes``: dashboard summary.
- ``settings_routes``: holidays and leave categories.
- ``company_logo_routes``: company logo (registered last, as in
  the original module).

Shared pieces: input validators in ``core_common``, session-token
issuing in ``app.services.sessions``. ``main`` keeps importing
``router`` from here, so the composition root and the route table
are unchanged.
"""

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
