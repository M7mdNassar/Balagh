import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from time import monotonic

from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

logger = logging.getLogger(__name__)


@dataclass
class DatabaseTimings:
    transactions: int = 0
    connect_ms: int = 0
    transaction_body_ms: int = 0
    transaction_exit_ms: int = 0


database_timings: ContextVar[DatabaseTimings | None] = ContextVar("database_timings", default=None)


class Database:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._pool: AsyncConnectionPool[AsyncConnection[DictRow]] | None = None

    @asynccontextmanager
    async def pooled(self, *, max_size: int = 4) -> AsyncIterator[None]:
        """One bounded pool for this runtime and login, owned by its event loop."""
        pool: AsyncConnectionPool[AsyncConnection[DictRow]] = AsyncConnectionPool(
            self._dsn,
            kwargs={"row_factory": dict_row, "connect_timeout": 5, "prepare_threshold": None},
            min_size=0,
            max_size=max_size,
            max_waiting=16,
            max_idle=120,
            timeout=5,
            check=AsyncConnectionPool.check_connection,
            open=False,
        )
        async with pool:
            self._pool = pool
            self._sample_at = monotonic()
            try:
                yield
            finally:
                self._pool = None

    @asynccontextmanager
    async def _connection(self) -> AsyncIterator[AsyncConnection[DictRow]]:
        if self._pool is None:
            # One-off commands and tests without a long-lived runtime.
            async with await AsyncConnection.connect(
                self._dsn, row_factory=dict_row, connect_timeout=5
            ) as conn:
                yield conn
        else:
            # Local counters only. Avoid a log entry for each empty queue poll.
            now = monotonic()
            if now - self._sample_at >= 60:
                fields = self._pool.pop_stats()
                fields["window_ms"] = int((now - self._sample_at) * 1000)
                self._sample_at = now
                logger.info("database_pool", extra={"fields": fields})
            async with self._pool.connection() as pooled:
                yield pooled

    @asynccontextmanager
    async def transaction(
        self, *, vectors: bool = False
    ) -> AsyncIterator[AsyncConnection[DictRow]]:
        timings = database_timings.get()
        started = monotonic()
        body_started = exit_started = None
        try:
            async with self._connection() as connection:
                body_started = monotonic()
                try:
                    path = "pg_catalog, public, extensions" if vectors else "pg_catalog, public"
                    await connection.execute(
                        f"SET LOCAL search_path TO {path}; SET LOCAL statement_timeout TO 5000",
                        prepare=False,
                    )
                    yield connection
                finally:
                    exit_started = monotonic()
        finally:
            if timings is not None:
                finished = monotonic()
                timings.transactions += 1
                timings.connect_ms += int(((body_started or finished) - started) * 1000)
                if body_started is not None and exit_started is not None:
                    timings.transaction_body_ms += int((exit_started - body_started) * 1000)
                    timings.transaction_exit_ms += int((finished - exit_started) * 1000)
