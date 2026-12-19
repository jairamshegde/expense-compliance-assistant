"""Conversation threads: titles and when each was last used, for the thread list.

The messages themselves live in the graph's checkpoints. A thread row exists once its first
message is sent; the title starts as that message and changes only when the user renames it.
Each thread belongs to one owner: a session's sandbox and one employee.
"""

import datetime as dt
from dataclasses import dataclass, replace
from typing import Any, Protocol

from psycopg.rows import class_row, tuple_row
from psycopg_pool import AsyncConnectionPool


@dataclass(frozen=True)
class Thread:
    thread_id: str
    title: str
    updated_at: dt.datetime  # Timezone-aware UTC.
    provider: str = "primary"  # The model it started on, and keeps: "primary" or "fallback".


@dataclass(frozen=True)
class Owner:
    """Who a thread belongs to: one login's sandbox and one employee in it."""

    sid: str
    employee_id: str


class ThreadStore(Protocol):
    """Every call names the owner. Another owner's thread is invisible and never changes."""

    async def touch(
        self, owner: Owner, thread_id: str, title: str | None = None, provider: str = "primary"
    ) -> None:
        """Mark the thread as used now. Creates it only when a title is given, on `provider`;
        never retitles and never changes the provider."""
        ...

    async def get(self, owner: Owner, thread_id: str) -> Thread | None: ...

    async def recent(self, owner: Owner) -> list[Thread]:
        """Most recently used first."""
        ...

    async def rename(self, owner: Owner, thread_id: str, title: str) -> None:
        """Set the title, creating the thread if it has no row yet."""
        ...

    async def delete(self, owner: Owner, thread_id: str) -> None: ...

    async def delete_sandbox(self, sid: str) -> list[str]:
        """Delete every thread in the sandbox, for all employees. Returns their ids."""
        ...


class MemoryThreadStore:
    """For tests. A restart loses the threads."""

    def __init__(self) -> None:
        # Kept in use order, oldest first, so equal timestamps still list in the right order.
        self._threads: dict[str, tuple[Owner, Thread]] = {}

    async def touch(
        self, owner: Owner, thread_id: str, title: str | None = None, provider: str = "primary"
    ) -> None:
        current = self._threads.get(thread_id)
        if current and current[0] != owner:
            return
        if current is None and title is None:
            return
        self._threads.pop(thread_id, None)
        now = dt.datetime.now(dt.UTC)
        thread = (
            replace(current[1], updated_at=now)
            if current
            else Thread(thread_id, str(title), now, provider)
        )
        self._threads[thread_id] = (owner, thread)

    async def get(self, owner: Owner, thread_id: str) -> Thread | None:
        current = self._threads.get(thread_id)
        return current[1] if current and current[0] == owner else None

    async def recent(self, owner: Owner) -> list[Thread]:
        return [t for o, t in reversed(self._threads.values()) if o == owner]

    async def rename(self, owner: Owner, thread_id: str, title: str) -> None:
        current = self._threads.get(thread_id)
        if current is None:
            await self.touch(owner, thread_id, title)
        elif current[0] == owner:
            self._threads[thread_id] = (owner, replace(current[1], title=title))

    async def delete(self, owner: Owner, thread_id: str) -> None:
        if await self.get(owner, thread_id):
            del self._threads[thread_id]

    async def delete_sandbox(self, sid: str) -> list[str]:
        ids = [tid for tid, (o, _) in self._threads.items() if o.sid == sid]
        for tid in ids:
            del self._threads[tid]
        return ids


class PostgresThreadStore:
    """The `threads` table, on the async pool the checkpointer also uses."""

    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def touch(
        self, owner: Owner, thread_id: str, title: str | None = None, provider: str = "primary"
    ) -> None:
        # clock_timestamp, not now(): two touches in one transaction still differ.
        if title is None:
            query = (
                "UPDATE threads SET updated_at = clock_timestamp() "
                "WHERE thread_id = %s AND sid = %s AND employee_id = %s"
            )
            params: tuple[str, ...] = (thread_id, owner.sid, owner.employee_id)
        else:
            # The WHERE keeps another owner's row as it is: a client cannot take a thread over.
            query = (
                "INSERT INTO threads (thread_id, title, sid, employee_id, provider, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, clock_timestamp()) "
                "ON CONFLICT (thread_id) DO UPDATE SET updated_at = EXCLUDED.updated_at "
                "WHERE threads.sid = EXCLUDED.sid AND threads.employee_id = EXCLUDED.employee_id"
            )
            params = (thread_id, title, owner.sid, owner.employee_id, provider)
        async with self._pool.connection() as conn:
            await conn.execute(query, params)

    async def get(self, owner: Owner, thread_id: str) -> Thread | None:
        found = await self._threads(owner, "AND thread_id = %s", (thread_id,))
        return found[0] if found else None

    async def recent(self, owner: Owner) -> list[Thread]:
        return await self._threads(owner, "ORDER BY updated_at DESC", ())

    async def rename(self, owner: Owner, thread_id: str, title: str) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(
                "INSERT INTO threads (thread_id, title, sid, employee_id) VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (thread_id) DO UPDATE SET title = EXCLUDED.title "
                "WHERE threads.sid = EXCLUDED.sid AND threads.employee_id = EXCLUDED.employee_id",
                (thread_id, title, owner.sid, owner.employee_id),
            )

    async def delete(self, owner: Owner, thread_id: str) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(
                "DELETE FROM threads WHERE thread_id = %s AND sid = %s AND employee_id = %s",
                (thread_id, owner.sid, owner.employee_id),
            )

    async def delete_sandbox(self, sid: str) -> list[str]:
        async with self._pool.connection() as conn:
            # Tuple rows whatever the pool's row factory: the app's pool returns dicts.
            cur = conn.cursor(row_factory=tuple_row)
            await cur.execute("DELETE FROM threads WHERE sid = %s RETURNING thread_id", (sid,))
            return [row[0] for row in await cur.fetchall()]

    async def _threads(self, owner: Owner, rest: str, params: tuple[str, ...]) -> list[Thread]:
        async with self._pool.connection() as conn:
            cur = conn.cursor(row_factory=class_row(Thread))
            await cur.execute(
                "SELECT thread_id, title, updated_at, provider FROM threads "
                f"WHERE sid = %s AND employee_id = %s {rest}",
                (owner.sid, owner.employee_id, *params),
            )
            return await cur.fetchall()
