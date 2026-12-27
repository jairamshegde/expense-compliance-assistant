"""Sandboxes in Postgres: private workspaces, each filled with a copy of the seed expenses."""

import hashlib
import hmac
import uuid
from datetime import date
from typing import Any, Protocol

from psycopg.rows import tuple_row
from psycopg_pool import AsyncConnectionPool

from expense_compliance.expenses.postgres import copy_seed


def ip_hash(ip: str, key: str) -> str:
    """A keyed hash of a client IP address, so the raw address is never stored."""
    return hmac.new(key.encode(), ip.encode(), hashlib.sha256).hexdigest()


class SandboxStore(Protocol):
    async def create(self, user_id: int, ip_hash: str) -> str:
        """A new sandbox with the seed expenses copied in. Returns its sid."""
        ...

    async def latest(self, user_id: int) -> str | None:
        """The sid of this account's newest sandbox, or None when it has none."""
        ...

    async def refill(self, sid: str) -> None:
        """Delete the sandbox's expenses and copy the seed in again. The sid stays."""
        ...

    async def logins_today(self, user_id: int, ip_hash: str, day: date) -> int:
        """Sandboxes this account created from this network on that UTC day."""
        ...


class PostgresSandboxStore:
    def __init__(self, pool: AsyncConnectionPool[Any], seed_rows: list[dict[str, Any]]) -> None:
        self._pool = pool
        self._seed_rows = seed_rows

    async def create(self, user_id: int, ip_hash: str) -> str:
        sid = str(uuid.uuid4())
        async with self._pool.connection() as conn, conn.transaction():
            await conn.execute(
                "INSERT INTO sandboxes (sid, user_id, ip_hash) VALUES (%s, %s, %s)",
                (sid, user_id, ip_hash),
            )
            await copy_seed(conn, sid, self._seed_rows)
        return sid

    async def latest(self, user_id: int) -> str | None:
        async with self._pool.connection() as conn:
            cur = await conn.cursor(row_factory=tuple_row).execute(
                "SELECT sid FROM sandboxes WHERE user_id = %s ORDER BY created_at DESC LIMIT 1",
                (user_id,),
            )
            row = await cur.fetchone()
        return str(row[0]) if row else None

    async def refill(self, sid: str) -> None:
        async with self._pool.connection() as conn, conn.transaction():
            await conn.execute("DELETE FROM expenses WHERE sandbox_id = %s", (sid,))
            await copy_seed(conn, sid, self._seed_rows)

    async def logins_today(self, user_id: int, ip_hash: str, day: date) -> int:
        async with self._pool.connection() as conn:
            # Rows by position, whatever row factory the pool uses.
            cur = await conn.cursor(row_factory=tuple_row).execute(
                "SELECT count(*) FROM sandboxes WHERE user_id = %s AND ip_hash = %s "
                "AND (created_at AT TIME ZONE 'UTC')::date = %s",
                (user_id, ip_hash, day),
            )
            row = await cur.fetchone()
        return int(row[0]) if row else 0
