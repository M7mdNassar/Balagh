"""Tenant-scoped AI receipts. Store operation references, never provider payloads."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Literal
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import DictRow
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from balagh.knowledge.model import MODEL
from balagh.processing.adapters import AdapterError
from balagh.processing.database import Database

Feature = Literal["speech", "vision", "citizen", "employee", "policy", "semantic", "analytics"]
PERIOD = "date_trunc('month', now(), 'Asia/Hebron')"
tokens: ContextVar[int | None] = ContextVar("provider_tokens", default=None)
logger = logging.getLogger(__name__)


class Controls(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    disabled: list[Feature] = Field(default_factory=list, max_length=7)
    monthly_requests: int | None = Field(default=None, ge=0, le=10_000_000)


async def controls(conn: AsyncConnection[DictRow], tenant: UUID, *, lock: bool = False) -> Controls:
    if lock:
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("ai:" + str(tenant),)
        )
    row = await (
        await conn.execute(
            "SELECT value FROM app_config WHERE municipality_id=%s AND key='ai_controls'",
            (tenant,),
        )
    ).fetchone()
    return Controls.model_validate(row["value"]) if row else Controls()


async def reserve_query(
    conn: AsyncConnection[DictRow],
    tenant: UUID,
    subject: UUID,
    operation: Literal["employee_query", "citizen_query"],
) -> UUID:
    """Commit the local embedding receipt with the lease, before leaving PostgreSQL."""
    row = await (
        await conn.execute(
            """INSERT INTO ai_executions
            (municipality_id,subject_id,operation,provider,model,outcome)
            VALUES (%s,%s,%s,'local',%s,'RUNNING') RETURNING id""",
            (tenant, subject, operation, MODEL),
        )
    ).fetchone()
    assert row
    key: UUID = row["id"]
    return key


DispatchCheck = Callable[[AsyncConnection[DictRow]], Awaitable[bool]]


async def reserve(
    db: Database,
    tenant: UUID,
    subject: UUID,
    operation: str,
    model: str,
    authorized: DispatchCheck | None = None,
) -> tuple[UUID, str | None]:
    hosted = model != MODEL
    async with db.transaction() as conn:
        # Count reservations, including in-flight calls, under a short cross-process lock.
        policy = await controls(conn, tenant, lock=hosted)
        error = None
        if operation in policy.disabled:
            error = "municipal_pause"
        elif hosted and policy.monthly_requests is not None:
            used = await (
                await conn.execute(
                    f"""SELECT count(*) AS n FROM ai_executions WHERE municipality_id=%s
                AND provider='groq' AND started_at>={PERIOD} AND outcome<>'BLOCKED'""",
                    (tenant,),
                )
            ).fetchone()
            if used and used["n"] >= policy.monthly_requests:
                error = "monthly_limit"
        if not error and authorized and not await authorized(conn):
            raise AdapterError("authorization_changed", transient=False)
        row = await (
            await conn.execute(
                """INSERT INTO ai_executions
            (municipality_id,subject_id,operation,provider,model,outcome,error_code,finished_at)
            VALUES(%s,%s,%s,%s,%s,%s,%s,CASE WHEN %s THEN clock_timestamp() END) RETURNING id""",
                (
                    tenant,
                    subject,
                    operation,
                    "groq" if hosted else "local",
                    model,
                    "BLOCKED" if error else "RUNNING",
                    error,
                    error is not None,
                ),
            )
        ).fetchone()
        assert row
        return row["id"], error


@asynccontextmanager
async def execution(
    db: Database,
    tenant: UUID,
    subject: UUID,
    operation: str,
    model: str = MODEL,
    *,
    enabled: bool = True,
    authorized: DispatchCheck | None = None,
) -> AsyncIterator[None]:
    if not enabled:  # fixture adapters never consume the municipal allowance
        yield
        return
    key, error = await reserve(db, tenant, subject, operation, model, authorized)
    if error:
        raise AdapterError(error, transient=False)
    async with record_execution(db, key, model):
        yield


@asynccontextmanager
async def record_execution(db: Database, key: UUID, model: str = MODEL) -> AsyncIterator[None]:
    error = None
    token = tokens.set(None)
    try:
        yield
    except BaseException as exc:
        error = "execution_failed"
        if isinstance(exc, AdapterError):
            error = (
                exc.code
                if exc.code
                in {
                    "provider_timeout",
                    "rate_limited",
                    "invalid_provider_output",
                    "invalid_asr_result",
                    "upstream_transport_error",
                    "upstream_http_error",
                    "provider_output_too_large",
                }
                else "provider_error"
            )
        elif isinstance(exc, ValidationError):
            error = "invalid_provider_output"
        elif isinstance(exc, (TimeoutError, asyncio.CancelledError)):
            error = "interrupted"
        elif isinstance(exc, ValueError):
            error = "invalid_input" if model == MODEL else "invalid_provider_output"
        raise
    finally:
        count = tokens.get()
        tokens.reset(token)
        # A receipt failure must not cause a second paid call or discard a valid result.
        try:
            async with db.transaction() as conn:
                await conn.execute(
                    """UPDATE ai_executions SET outcome=%s,finished_at=clock_timestamp(),
                    error_code=%s,tokens=%s WHERE id=%s AND outcome='RUNNING'""",
                    ("FAILED" if error else "SUCCEEDED", error, count, key),
                )
        except Exception as exc:
            logger.warning("receipt_finish_failed error=%s", type(exc).__name__)
