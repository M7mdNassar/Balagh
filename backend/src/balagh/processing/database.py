from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row


class Database:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[AsyncConnection[DictRow]]:
        async with await AsyncConnection.connect(
            self._dsn,
            row_factory=dict_row,
            connect_timeout=5,
        ) as connection:
            await connection.execute("SET LOCAL search_path TO pg_catalog, public")
            await connection.execute("SET LOCAL statement_timeout TO 5000")
            yield connection
