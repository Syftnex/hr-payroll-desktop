"""Health endpoint used by the desktop shell before loading the UI (FR-INS-004)."""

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
