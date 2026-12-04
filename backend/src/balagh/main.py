import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from balagh.core.config import Settings
from balagh.core.logging import configure_logging


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.settings = Settings()
    configure_logging()
    logging.getLogger(__name__).info("API started")
    yield


app = FastAPI(title="Balagh", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


class Health(BaseModel):
    status: Literal["ok"] = "ok"


@app.get("/api/v1/health")
def health() -> Health:
    return Health()
