import asyncio
import logging
import re
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from time import monotonic
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from psycopg import AsyncConnection
from psycopg import Error as DatabaseError
from pydantic import BaseModel
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.staticfiles import StaticFiles

from balagh.citizen import router as citizen_router
from balagh.core.config import Settings
from balagh.core.logging import configure_logging
from balagh.mini import router as mini_router
from balagh.processing.database import Database
from balagh.processing.runtime import build_runtime, provider_client
from balagh.processing.webhook import TelegramIngress, WebhookTiming
from balagh.processing.webhook import router as telegram_router
from balagh.staff.admin import router as staff_admin_router
from balagh.staff.analytics import router as analytics_router
from balagh.staff.auth import build_staff
from balagh.staff.auth import router as staff_auth_router
from balagh.staff.duplicates import router as duplicates_router
from balagh.staff.library import router as library_router
from balagh.staff.operations import router as operations_router
from balagh.staff.reports import media_router
from balagh.staff.reports import router as staff_reports_router
from balagh.staff.review import router as staff_review_router
from balagh.staff.workflow import router as staff_workflow_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings()
    app.state.settings = settings
    configure_logging()
    logging.getLogger(__name__).info(
        "API started",
        extra={
            "fields": {
                "intake": settings.durable_processing_enabled,
                "staff": settings.staff_review_enabled,
                "workflow": settings.report_workflow_enabled,
                "tracking": settings.citizen_lifecycle_enabled,
                "questions": settings.citizen_rag_enabled,
                "asr": bool(
                    settings.groq_asr_enabled
                    and settings.groq_api_key
                    and not settings.use_fixture_adapters
                ),
            }
        },
    )
    app.state.web_assets = None
    if settings.web_dist_dir:
        if not (settings.web_dist_dir / "index.html").is_file():
            raise ValueError("The configured React build is missing index.html.")
        app.state.web_assets = StaticFiles(directory=settings.web_dist_dir / "assets")
    app.state.telegram_ingress = TelegramIngress(settings.telegram_allowed_user_ids)
    app.state.intake = None
    app.state.staff = build_staff(settings) if settings.staff_review_enabled else None
    async with (
        provider_client() as client,
        AsyncExitStack() as resources,
    ):
        app.state.http = client
        # One bounded pool for the API login. No pool is shared across processes or roles.
        database = app.state.staff.database if app.state.staff else None
        if settings.durable_processing_enabled:
            intake = build_runtime(settings, client).intake
            database = intake.database
            app.state.intake = intake
        if (
            database is None
            and settings.citizen_lifecycle_enabled
            and settings.processing_database_url
        ):
            database = Database(settings.processing_database_url.get_secret_value())
        if database is not None:
            await resources.enter_async_context(database.pooled())
            if app.state.staff:
                app.state.staff.database = database
        app.state.api_database = database
        try:
            yield
        finally:
            app.state.intake = None


app = FastAPI(title="Balagh", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


app.add_middleware(WebhookTiming)
app.include_router(telegram_router)
app.include_router(mini_router, prefix="/api/v1")
app.include_router(citizen_router, prefix="/api/v1")
app.include_router(staff_auth_router, prefix="/api/v1")
app.include_router(library_router, prefix="/api/v1")
app.include_router(duplicates_router, prefix="/api/v1")
app.include_router(analytics_router, prefix="/api/v1")
app.include_router(staff_admin_router, prefix="/api/v1")
app.include_router(operations_router, prefix="/api/v1")
app.include_router(staff_reports_router, prefix="/api/v1")
app.include_router(media_router, prefix="/api/v1")
app.include_router(staff_review_router, prefix="/api/v1")
app.include_router(staff_workflow_router, prefix="/api/v1")


PRIVATE_PATHS = (
    "/api/v1/mini/",
    "/api/v1/auth/",
    "/api/v1/staff/",
    "/api/v1/reports/",
    "/api/v1/citizen/",
)
SUPPORTED_SCHEMA_REVISIONS = {
    "0004",
    "0005",
    "0006",
    "0007",
    "0008",
    "0009",
    "0010",
    "0011",
    "0012",
    "0013",
    "0014",
    "0015",
    "0016",
    "0017",
    "0018",
    "0019",
    "0020",
    "0021",
    "0022",
    "0023",
}


@app.middleware("http")
async def prevent_staff_response_caching(
    request: Request, call_next: RequestResponseEndpoint
) -> Response:
    started = monotonic()
    if not request.url.path.startswith(PRIVATE_PATHS):
        return await call_next(request)
    request_id = uuid4().hex
    try:
        response = await call_next(request)
    except DatabaseError as error:
        route = request.scope.get("route")
        logging.getLogger(__name__).warning(
            "staff_database_error",
            extra={
                "fields": {
                    "request_id": request_id,
                    "route": getattr(route, "path", "staff"),
                    "error_class": type(error).__name__,
                    "sqlstate": error.sqlstate,
                }
            },
        )
        response = JSONResponse({"detail": "Staff service unavailable"}, status_code=503)
    response.headers["Server-Timing"] = f"app;dur={(monotonic() - started) * 1000:.1f}"
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Request-ID"] = request_id
    return response


@app.exception_handler(RequestValidationError)
async def suppress_sensitive_validation_inputs(
    request: Request, error: RequestValidationError
) -> Response:
    if request.url.path.startswith(PRIVATE_PATHS):
        detail = (
            "Invalid request"
            if request.url.path.startswith("/api/v1/citizen/")
            else ("Invalid staff request")
        )
        return JSONResponse({"detail": detail}, status_code=422)
    return await request_validation_exception_handler(request, error)


class Health(BaseModel):
    status: Literal["ok"] = "ok"


@app.get("/api/v1/health")
def health(request: Request, response: Response) -> Health:
    commit = request.app.state.settings.render_git_commit
    if re.fullmatch("[a-f0-9]{40}", commit):
        response.headers["X-Balagh-Release"] = commit
    response.headers["Cache-Control"] = "no-store"
    return Health()


@app.get("/api/v1/services")
def services(request: Request) -> dict[str, bool]:
    settings: Settings = request.app.state.settings
    return {
        "questions": settings.durable_processing_enabled and settings.citizen_rag_enabled,
        "tracking": settings.durable_processing_enabled and settings.citizen_lifecycle_enabled,
    }


@app.get("/api/v1/ready")
async def readiness(request: Request) -> Health:
    settings: Settings = request.app.state.settings
    dsn = settings.processing_database_url
    if not dsn:
        raise HTTPException(503, "Service unavailable")
    # One fully qualified read avoids transaction setup and commit round trips.
    started = monotonic()
    connected = None
    outcome = "unavailable"
    try:
        async with asyncio.timeout(5):
            async with await AsyncConnection.connect(
                dsn.get_secret_value(), autocommit=True, connect_timeout=5
            ) as connection:
                connected = monotonic()
                rows = await (
                    await connection.execute(
                        "SELECT version_num FROM public.alembic_version LIMIT 2"
                    )
                ).fetchall()
        outcome = "ok"
    except (DatabaseError, TimeoutError) as exc:
        outcome = type(exc).__name__
        raise HTTPException(503, "Service unavailable") from None
    finally:
        finished = monotonic()
        logging.getLogger(__name__).info(
            "readiness_database",
            extra={
                "fields": {
                    "connect_ms": int(((connected or finished) - started) * 1000),
                    "query_ms": int((finished - connected) * 1000) if connected else None,
                    "outcome": outcome,
                }
            },
        )
    minimum = "0004"
    if (
        settings.report_workflow_enabled
        or settings.citizen_lifecycle_enabled
        or settings.citizen_rag_enabled
        or settings.durable_processing_enabled
    ):
        minimum = "0022" if settings.groq_analytics_enabled else "0021"
    if settings.mini_app_enabled:
        minimum = "0023"
    revisions = {revision for revision in SUPPORTED_SCHEMA_REVISIONS if revision >= minimum}
    if len(rows) != 1 or rows[0][0] not in revisions:
        raise HTTPException(503, "Service unavailable")
    return Health()


@app.get("/mini", include_in_schema=False)
def mini_index(request: Request) -> FileResponse:
    settings: Settings = request.app.state.settings
    if (
        not settings.web_dist_dir
        or not settings.mini_app_enabled
        or not settings.durable_processing_enabled
    ):
        raise HTTPException(404)
    return FileResponse(
        settings.web_dist_dir / "mini.html",
        headers={
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": (
                "default-src 'self'; "
                "script-src 'self' https://telegram.org; "
                "img-src 'self' blob: data: https://tile.openstreetmap.org; "
                "media-src blob:; "
                "style-src 'self' 'unsafe-inline'; "
                "object-src 'none'; "
                "base-uri 'none'; "
                "form-action 'none'"
            ),
        },
    )


@app.get("/", include_in_schema=False)
@app.get("/track", include_in_schema=False)
@app.get("/track/{report_id}", include_in_schema=False)
@app.get("/staff/library", include_in_schema=False)
@app.get("/staff/analytics", include_in_schema=False)
@app.get("/staff/overview", include_in_schema=False)
@app.get("/staff/admin", include_in_schema=False)
@app.get("/staff", include_in_schema=False)
@app.get("/staff/reports/{report_id}", include_in_schema=False)
def web_index(request: Request, report_id: str | None = None) -> FileResponse:
    settings: Settings = request.app.state.settings
    if not settings.web_dist_dir:
        raise HTTPException(404)
    return FileResponse(
        settings.web_dist_dir / "index.html",
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


@app.get("/assets/{path:path}", include_in_schema=False)
async def web_asset(request: Request, path: str) -> Response:
    assets: StaticFiles | None = request.app.state.web_assets
    if assets is None:
        raise HTTPException(404)
    response = await assets.get_response(path, request.scope)
    if response.status_code == 200 and re.search(r"-[a-zA-Z0-9_-]{8,}\.", path):
        response.headers["Cache-Control"] = "public,max-age=31536000,immutable"
    return response
