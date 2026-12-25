"""Health endpoint used by the desktop shell before loading the UI (FR-INS-004).

When the shell spawns the sidecar it passes a fresh per-attempt nonce via
``HRPAYROLL_HEALTH_NONCE``; this endpoint echoes it back and the shell
navigates only if the echo matches the nonce it generated. The shell never
sends the nonce in the request, so a local process that wins the free-port
race cannot learn and reflect it — it does not know the value. The nonce
grants no API access; it only identifies this sidecar instance to the
shell during startup. In development (nonce unset) the field is omitted.
"""

from fastapi import APIRouter
from pydantic import BaseModel

from app import __version__
from app.core.config import get_settings

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    nonce: str | None = None


@router.get("/health", response_model=HealthResponse, response_model_exclude_none=True)
def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        service="syftnex-hr-payroll-desktop",
        version=__version__,
        nonce=get_settings().health_nonce,
    )
