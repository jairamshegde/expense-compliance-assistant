"""Usage per session and day: turns for the session limit, tokens for the daily ceiling."""

from datetime import date
from typing import Any, Protocol

from psycopg.rows import tuple_row
from psycopg_pool import AsyncConnectionPool


class UsageStore(Protocol):
    async def turns(self, sid: str) -> int:
        """Chat messages sent in this session, over all days."""
        ...

    async def tokens_today(self, user_id: int, day: date) -> int:
        """Input plus output tokens of every session of the account on that day."""
        ...

    async def record(
        self,
        sid: str,
        user_id: int,
        day: date,
        requests: int,
        input_tokens: int,
        output_tokens: int,
    ) -> None:
        """Adds to the session's row for that day, creating it."""
        ...


class PostgresUsageStore:
    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def turns(self, sid: str) -> int:
        return await self._sum(
            "SELECT coalesce(sum(requests), 0) FROM usage WHERE sid = %s", (sid,)
        )

    async def tokens_today(self, user_id: int, day: date) -> int:
        return await self._sum(
            "SELECT coalesce(sum(input_tokens + output_tokens), 0) FROM usage "
            "WHERE user_id = %s AND day = %s",
            (user_id, day),
        )

    async def record(
        self,
        sid: str,
        user_id: int,
        day: date,
        requests: int,
        input_tokens: int,
        output_tokens: int,
    ) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                INSERT INTO usage (sid, user_id, day, requests, input_tokens, output_tokens)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (sid, day) DO UPDATE SET
                    requests = usage.requests + EXCLUDED.requests,
                    input_tokens = usage.input_tokens + EXCLUDED.input_tokens,
                    output_tokens = usage.output_tokens + EXCLUDED.output_tokens
                """,
                (sid, user_id, day, requests, input_tokens, output_tokens),
            )

    async def _sum(self, query: str, params: tuple[Any, ...]) -> int:
        async with self._pool.connection() as conn:
            # Rows by position, whatever row factory the pool uses.
            cur = await conn.cursor(row_factory=tuple_row).execute(query, params)
            row = await cur.fetchone()
        return int(row[0]) if row else 0
