"""Composition root: routers, RFC 9457 errors, frontend static serving."""

import asyncio
import logging
import logging.handlers
import re
import uuid
from http import HTTPStatus
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Receive, Scope, Send

from app import __version__
from app.api.admin_routes import router as admin_router
from app.api.core_routes import router as core_router
from app.api.deps import DomainError
from app.api.health import router as health_router
from app.api.notification_routes import router as notification_router
from app.api.payroll_routes import router as payroll_router
from app.api.people_routes import router as people_router
from app.api.security_routes import router as security_router
from app.core.config import get_settings
from app.core.fsperms import ensure_private_dir, restrict_file
from app.core.paths import ensure_data_dirs, logs_dir
from app.db import models  # noqa: F401  (register tables)
from app.db.compat import (
    CURRENT_SCHEMA_VERSION,
    ensure_schema_columns,
    missing_schema_pieces,
    schema_version,
    stamp_schema_version,
)
from app.db.encrypted_types import (
    encrypt_plaintext_columns,
    plaintext_sensitive_count,
)
from app.db.session import Base, SessionLocal, engine, restrict_database_files

_settings = get_settings()
app = FastAPI(
    title="Syftnex HR & Payroll",
    version=__version__,
    description="Local-only API. Binds to loopback; no LAN exposure.",
    # Interactive API docs only in development; the shipped desktop
    # build must not expose an unauthenticated API explorer.
    docs_url="/docs" if _settings.environment == "development" else None,
    redoc_url="/redoc" if _settings.environment == "development" else None,
    openapi_url=("/openapi.json" if _settings.environment == "development" else None),
)
app.include_router(health_router)
app.include_router(core_router)
app.include_router(people_router)
app.include_router(payroll_router)
app.include_router(admin_router)
app.include_router(notification_router)
app.include_router(security_router)


class _RestoreLockMiddleware:
    """Reader/writer lock around restore and setup.

    Normal requests run concurrently (shared). Restore and setup run
    exclusively: while either is in flight no other request reads or
    writes, so the database/files swap cannot race a concurrent
    write and two setup requests cannot interleave. Writer-preference
    so a stream of readers cannot starve a restore.
    """

    _EXCLUSIVE_PATHS = {"/api/backup/restore", "/api/setup"}

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._condition = asyncio.Condition()
        self._readers = 0
        self._writer_active = False
        self._writers_waiting = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        exclusive = scope.get("path") in self._EXCLUSIVE_PATHS and scope.get(
            "method"
        ) in ("POST", "PUT", "DELETE", "PATCH")
        if exclusive:
            async with self._condition:
                self._writers_waiting += 1
                try:
                    await self._condition.wait_for(
                        lambda: not self._writer_active and self._readers == 0
                    )
                finally:
                    self._writers_waiting -= 1
                self._writer_active = True
            try:
                await self.app(scope, receive, send)
            finally:
                async with self._condition:
                    self._writer_active = False
                    self._condition.notify_all()
        else:
            async with self._condition:
                await self._condition.wait_for(
                    lambda: not self._writer_active and self._writers_waiting == 0
                )
                self._readers += 1
            try:
                await self.app(scope, receive, send)
            finally:
                async with self._condition:
                    self._readers -= 1
                    if self._readers == 0:
                        self._condition.notify_all()


app.add_middleware(_RestoreLockMiddleware)


def _init_db() -> None:
    """Create documented data dirs (FR-INS-003) and tables.

    Alembic via `python -m app.migrate` (verified backup first) is the
    canonical upgrade path. Startup create_all + the additive column
    shim keep a local run against an older database from crashing —
    but they are schema mutations, so when an existing database with
    data needs them (missing tables/columns or an older schema
    version), a verified pre-migration backup is taken first and
    startup aborts without mutating if that backup fails
    (FR-UPD-002 / standards: backup verified before migration). The
    same applies to encrypting legacy plaintext sensitive columns:
    a verified (data-key encrypted) backup precedes the in-place
    encryption, which is idempotent and transactional.
    """
    settings = get_settings()
    ensure_data_dirs(settings)
    url = settings.database_url
    db_file = None
    if url.startswith("sqlite:///"):
        db_file = Path(url.removeprefix("sqlite:///"))
        ensure_private_dir(db_file.parent)
    if db_file is not None and db_file.exists() and db_file.stat().st_size > 0:
        from sqlalchemy import inspect as sa_inspect

        existing_tables = set(sa_inspect(engine).get_table_names())
        expected_tables = set(Base.metadata.tables)
        needs_migration = (
            not expected_tables.issubset(existing_tables)
            or bool(missing_schema_pieces(engine))
            or schema_version(engine) < CURRENT_SCHEMA_VERSION
            or plaintext_sensitive_count(engine) > 0
        )
        has_data = "companies" in existing_tables
        if needs_migration and has_data:
            from app.core.paths import backups_dir
            from app.db.models import utcnow
            from app.services.backup import BackupError, write_verified_backup

            stamp = utcnow().strftime("%Y%m%d-%H%M%S")
            destination = backups_dir() / f"pre-migration-backup-{stamp}.zip.enc"
            try:
                with SessionLocal() as session:
                    write_verified_backup(destination, session=session)
            except BackupError as exc:
                raise RuntimeError(
                    "Pre-migration backup failed; database schema was "
                    f"not changed. ({exc})"
                ) from exc
    Base.metadata.create_all(engine)
    ensure_schema_columns(engine)
    encrypt_plaintext_columns(engine)
    stamp_schema_version(engine)
    restrict_database_files(settings.database_url)
    _setup_file_logging()


LOG_MAX_BYTES = 5_000_000
LOG_BACKUP_COUNT = 5


def _setup_file_logging() -> None:
    """Rotating application log at data/logs/app.log (FR-INS-003).

    Rotates at LOG_MAX_BYTES keeping LOG_BACKUP_COUNT old files, so
    the log cannot grow without bound. Log files are owner-only.
    """
    logger = logging.getLogger("syftnex")
    if any(
        isinstance(h, logging.handlers.RotatingFileHandler) for h in logger.handlers
    ):
        return
    ensure_private_dir(logs_dir())
    log_path = logs_dir() / "app.log"
    try:
        handler = logging.handlers.RotatingFileHandler(
            log_path,
            maxBytes=LOG_MAX_BYTES,
            backupCount=LOG_BACKUP_COUNT,
            encoding="utf-8",
        )
    except OSError:
        return
    restrict_file(log_path)
    for rotated in logs_dir().glob("app.log.*"):
        restrict_file(rotated)
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    )
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.info("Syftnex HR & Payroll backend starting (loopback only)")


_init_db()


_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
logger = logging.getLogger("syftnex")


def _request_id(request: Request) -> str:
    """Bounded, validated client request ID, else server-generated."""
    supplied = request.headers.get("x-request-id", "")
    return supplied if _REQUEST_ID.match(supplied) else uuid.uuid4().hex


def _error(
    status: int,
    code: str,
    detail: str,
    request: Request,
    *,
    errors: list[dict[str, str]] | None = None,
) -> JSONResponse:
    """RFC 9457 problem details, keeping the stable ``code``/``detail``/
    ``requestId`` fields the frontend and API contract already consume."""
    request_id = _request_id(request)
    content: dict[str, object] = {
        "type": f"about:blank#{code}",
        "title": HTTPStatus(status).phrase if status in HTTPStatus else "Error",
        "status": status,
        "code": code,
        "detail": detail,
        "requestId": request_id,
    }
    if errors:
        content["errors"] = errors
    return JSONResponse(
        status_code=status,
        content=content,
        media_type="application/problem+json",
        headers={"X-Request-ID": request_id},
    )


@app.exception_handler(DomainError)
async def domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
    return _error(exc.status, exc.code, exc.detail, request)


@app.exception_handler(IntegrityError)
async def integrity_error_handler(
    request: Request, exc: IntegrityError
) -> JSONResponse:
    # Unique/constraint races (employee code, username, payroll
    # month, company singleton) are conflicts, not 500s. Constraint
    # detail stays in the local log; the body leaks no SQL.
    logger.warning(
        "Integrity conflict (requestId=%s): %s",
        _request_id(request),
        type(exc).__name__,
    )
    return _error(
        409,
        "conflict",
        "The change conflicts with existing data; refresh and try again",
        request,
    )


@app.exception_handler(RequestValidationError)
async def validation_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    errors = [
        {
            "field": ".".join(str(part) for part in item.get("loc", [])[1:]),
            "code": str(item.get("type", "invalid")),
            "message": str(item.get("msg", "Invalid input")),
        }
        for item in exc.errors()
    ]
    first = errors[0] if errors else {"field": "", "message": "Invalid input"}
    detail = first["message"]
    if first["field"]:
        detail = f"{first['field']}: {detail}"
    return _error(422, "validation_error", detail, request, errors=errors)


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    codes = {404: "not_found", 405: "method_not_allowed"}
    detail = exc.detail if isinstance(exc.detail, str) else "Request failed"
    return _error(
        exc.status_code, codes.get(exc.status_code, "http_error"), detail, request
    )


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
    # Causal detail stays in the restricted local log, correlated by the
    # request ID returned to the client; the body never leaks internals.
    logger.exception("Unhandled error (requestId=%s)", _request_id(request))
    return _error(500, "internal_error", "Unexpected server error", request)


# Serve the built frontend at / when present, without shadowing /api or /health.
_FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _FRONTEND_DIST.is_dir() and (_FRONTEND_DIST / "index.html").exists():
    app.mount("/", StaticFiles(directory=_FRONTEND_DIST, html=True), name="frontend")


def run() -> None:
    """Run the local backend on loopback only."""
    import uvicorn

    settings = get_settings()
    uvicorn.run(app, host=settings.host, port=settings.port)


if __name__ == "__main__":
    run()
