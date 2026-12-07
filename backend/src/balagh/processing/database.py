from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from time import monotonic

from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row


@dataclass
class DatabaseTimings:
    connect_ms: int = 0
    transaction_body_ms: int = 0
    transaction_exit_ms: int = 0


database_timings: ContextVar[DatabaseTimings | None] = ContextVar("database_timings", default=None)


class Database:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[AsyncConnection[DictRow]]:
        timings = database_timings.get()
        started = monotonic()
        try:
            connection = await AsyncConnection.connect(
                self._dsn, row_factory=dict_row, connect_timeout=5
            )
        finally:
            if timings is not None:
                timings.connect_ms += int((monotonic() - started) * 1000)
        body_started = exit_started = monotonic()
        try:
            async with connection:
                try:
                    await connection.execute("SET LOCAL search_path TO pg_catalog, public")
                    await connection.execute("SET LOCAL statement_timeout TO 5000")
                    yield connection
                finally:
                    exit_started = monotonic()
                    if timings is not None:
                        timings.transaction_body_ms += int((exit_started - body_started) * 1000)
        finally:
            if timings is not None:
                timings.transaction_exit_ms += int((monotonic() - exit_started) * 1000)
