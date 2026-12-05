import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

import httpx2 as http
from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from psycopg import Error as DatabaseError
from pydantic import BaseModel
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import JSONResponse, Response

from balagh.core.config import Settings
from balagh.core.logging import configure_logging
from balagh.processing.runtime import build_runtime
from balagh.processing.webhook import router as telegram_router
from balagh.staff.auth import build_staff
from balagh.staff.auth import router as staff_auth_router
from balagh.staff.reports import media_router
from balagh.staff.reports import router as staff_reports_router
from balagh.staff.review import router as staff_review_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings()
    app.state.settings = settings
    configure_logging()
    logging.getLogger(__name__).info("API started")
    app.state.intake = None
    app.state.staff = build_staff(settings) if settings.staff_review_enabled else None
    async with http.AsyncClient(timeout=8, follow_redirects=False, trust_env=False) as client:
        app.state.http = client
        if settings.durable_processing_enabled:
            app.state.intake = build_runtime(settings, client).intake
        try:
            yield
        finally:
            app.state.intake = None


app = FastAPI(title="Balagh", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


app.include_router(telegram_router)
app.include_router(staff_auth_router, prefix="/api/v1")
app.include_router(staff_reports_router, prefix="/api/v1")
app.include_router(media_router, prefix="/api/v1")
app.include_router(staff_review_router, prefix="/api/v1")


STAFF_PATHS = ("/api/v1/auth/", "/api/v1/staff/", "/api/v1/reports/")


@app.middleware("http")
async def prevent_staff_response_caching(
    request: Request, call_next: RequestResponseEndpoint
) -> Response:
    if not request.url.path.startswith(STAFF_PATHS):
        return await call_next(request)
    try:
        response = await call_next(request)
    except DatabaseError as error:
        logging.getLogger(__name__).warning(
            "staff_database_unavailable error=%s", type(error).__name__
        )
        response = JSONResponse({"detail": "Staff service unavailable"}, status_code=503)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(RequestValidationError)
async def suppress_sensitive_validation_inputs(
    request: Request, error: RequestValidationError
) -> Response:
    if request.url.path.startswith(STAFF_PATHS):
        return JSONResponse({"detail": "Invalid staff request"}, status_code=422)
    return await request_validation_exception_handler(request, error)


class Health(BaseModel):
    status: Literal["ok"] = "ok"


@app.get("/api/v1/health")
def health() -> Health:
    return Health()
