"""Conversation threads: titles and when each was last used, for the thread list.

The messages themselves live in the graph's checkpoints. A thread row exists once its first
message is sent; the title starts as that message and changes only when the user renames it.
"""

import datetime as dt
from dataclasses import dataclass, replace
from typing import Any, Protocol

from psycopg.rows import class_row
from psycopg_pool import AsyncConnectionPool


@dataclass(frozen=True)
class Thread:
    thread_id: str
    title: str
    updated_at: dt.datetime  # Timezone-aware UTC.


class ThreadStore(Protocol):
    async def touch(self, thread_id: str, title: str | None = None) -> None:
        """Mark the thread as used now. Creates it only when a title is given; never retitles."""
        ...

    async def get(self, thread_id: str) -> Thread | None: ...

    async def recent(self) -> list[Thread]:
        """Most recently used first."""
        ...

    async def rename(self, thread_id: str, title: str) -> None:
        """Set the title, creating the thread if it has no row yet."""
        ...

    async def delete(self, thread_id: str) -> None: ...


class MemoryThreadStore:
    """For tests and runs without a database. A restart loses the threads."""

    def __init__(self) -> None:
        # Kept in use order, oldest first, so equal timestamps still list in the right order.
        self._threads: dict[str, Thread] = {}

    async def touch(self, thread_id: str, title: str | None = None) -> None:
        current = self._threads.pop(thread_id, None)
        if current is None and title is None:
            return
        now = dt.datetime.now(dt.UTC)
        self._threads[thread_id] = (
            replace(current, updated_at=now) if current else Thread(thread_id, str(title), now)
        )

    async def get(self, thread_id: str) -> Thread | None:
        return self._threads.get(thread_id)

    async def recent(self) -> list[Thread]:
        return [*reversed(self._threads.values())]

    async def rename(self, thread_id: str, title: str) -> None:
        current = self._threads.get(thread_id)
        if current:
            self._threads[thread_id] = replace(current, title=title)
        else:
            await self.touch(thread_id, title)

    async def delete(self, thread_id: str) -> None:
        self._threads.pop(thread_id, None)


class PostgresThreadStore:
    """The `threads` table, on the async pool the checkpointer also uses."""

    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def touch(self, thread_id: str, title: str | None = None) -> None:
        # clock_timestamp, not now(): two touches in one transaction still differ.
        if title is None:
            query = "UPDATE threads SET updated_at = clock_timestamp() WHERE thread_id = %s"
            params: tuple[str, ...] = (thread_id,)
        else:
            query = (
                "INSERT INTO threads (thread_id, title, updated_at) "
                "VALUES (%s, %s, clock_timestamp()) "
                "ON CONFLICT (thread_id) DO UPDATE SET updated_at = EXCLUDED.updated_at"
            )
            params = (thread_id, title)
        async with self._pool.connection() as conn:
            await conn.execute(query, params)

    async def get(self, thread_id: str) -> Thread | None:
        found = await self._threads("WHERE thread_id = %s", (thread_id,))
        return found[0] if found else None

    async def recent(self) -> list[Thread]:
        return await self._threads("ORDER BY updated_at DESC", ())

    async def rename(self, thread_id: str, title: str) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(
                "INSERT INTO threads (thread_id, title) VALUES (%s, %s) "
                "ON CONFLICT (thread_id) DO UPDATE SET title = EXCLUDED.title",
                (thread_id, title),
            )

    async def delete(self, thread_id: str) -> None:
        async with self._pool.connection() as conn:
            await conn.execute("DELETE FROM threads WHERE thread_id = %s", (thread_id,))

    async def _threads(self, where: str, params: tuple[str, ...]) -> list[Thread]:
        async with self._pool.connection() as conn:
            cur = conn.cursor(row_factory=class_row(Thread))
            await cur.execute(f"SELECT thread_id, title, updated_at FROM threads {where}", params)
            return await cur.fetchall()
