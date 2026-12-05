import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

import httpx2 as http
from fastapi import FastAPI
from pydantic import BaseModel

from balagh.core.config import Settings
from balagh.core.logging import configure_logging
from balagh.processing.runtime import build_runtime
from balagh.processing.webhook import router as telegram_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings()
    app.state.settings = settings
    configure_logging()
    logging.getLogger(__name__).info("API started")
    app.state.intake = None
    async with http.AsyncClient(timeout=8, follow_redirects=False, trust_env=False) as client:
        if settings.durable_processing_enabled:
            app.state.intake = build_runtime(settings, client).intake
        try:
            yield
        finally:
            app.state.intake = None


app = FastAPI(title="Balagh", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


app.include_router(telegram_router)


class Health(BaseModel):
    status: Literal["ok"] = "ok"


@app.get("/api/v1/health")
def health() -> Health:
    return Health()
