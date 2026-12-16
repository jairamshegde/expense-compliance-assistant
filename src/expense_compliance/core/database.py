"""Postgres connections for the web API, and the LangGraph checkpointer on them.

Two pools, because the code around them runs both ways: the expense tools are sync, and the
checkpointer and the thread store are async. Nothing connects until `open`, so building the app
needs no database. Build it inside the event loop that will use it: the checkpointer keeps that
loop. Stores live in their feature modules; `wiring.py` puts them on these pools.
"""

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool, ConnectionPool


class Database:
    def __init__(self, url: str) -> None:
        self.pool: ConnectionPool = ConnectionPool(url, open=False)
        # The settings AsyncPostgresSaver needs for its own queries.
        self.apool: AsyncConnectionPool[AsyncConnection[DictRow]] = AsyncConnectionPool(
            url,
            open=False,
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        )
        self.checkpointer = AsyncPostgresSaver(self.apool)

    async def open(self) -> None:
        """Connect both pools and create LangGraph's checkpoint tables if they are missing."""
        self.pool.open(wait=True)
        await self.apool.open(wait=True)
        await self.checkpointer.setup()

    async def close(self) -> None:
        self.pool.close()
        await self.apool.close()
