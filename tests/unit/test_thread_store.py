"""The thread store contract, run on the in-memory store and on Postgres.

A Postgres async pool must open inside the event loop that uses it, so each test runs one
`async def` with `asyncio.run`, and the fixture hands out a factory instead of a store.
"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

import pytest
from psycopg_pool import AsyncConnectionPool

from expense_compliance.conversations.store import (
    MemoryThreadStore,
    PostgresThreadStore,
    ThreadStore,
)

OpenStore = Callable[[], AbstractAsyncContextManager[ThreadStore]]


@pytest.fixture(params=["memory", pytest.param("postgres", marks=pytest.mark.db)])
def open_store(request: pytest.FixtureRequest) -> OpenStore:
    if request.param == "memory":

        @asynccontextmanager
        async def memory() -> AsyncIterator[ThreadStore]:
            yield MemoryThreadStore()

        return memory

    url: str = request.getfixturevalue("db_url")

    @asynccontextmanager
    async def postgres() -> AsyncIterator[ThreadStore]:
        async with AsyncConnectionPool(url, min_size=1, max_size=2) as pool:
            yield PostgresThreadStore(pool)

    return postgres


def run(open_store: OpenStore, body: Callable[[ThreadStore], Awaitable[None]]) -> None:
    async def main() -> None:
        async with open_store() as store:
            await body(store)

    asyncio.run(main())


def test_touch_creates_then_keeps_title(open_store: OpenStore) -> None:
    async def body(store: ThreadStore) -> None:
        await store.touch("t1", "Add 72 for dinner")
        await store.touch("t1", "Other")

        thread = await store.get("t1")
        assert thread is not None and thread.title == "Add 72 for dinner"

    run(open_store, body)


def test_touch_without_title_does_not_create(open_store: OpenStore) -> None:
    async def body(store: ThreadStore) -> None:
        await store.touch("t9")

        assert await store.get("t9") is None

    run(open_store, body)


def test_recent_is_newest_first(open_store: OpenStore) -> None:
    async def body(store: ThreadStore) -> None:
        await store.touch("t1", "First")
        await store.touch("t2", "Second")
        await store.touch("t1")

        assert [t.thread_id for t in await store.recent()] == ["t1", "t2"]

    run(open_store, body)


def test_rename_survives_a_later_touch(open_store: OpenStore) -> None:
    async def body(store: ThreadStore) -> None:
        await store.touch("t1", "Add 72")
        await store.rename("t1", "Dinner")
        await store.touch("t1", "Add 72")

        thread = await store.get("t1")
        assert thread is not None and thread.title == "Dinner"

    run(open_store, body)


def test_rename_creates_a_missing_thread(open_store: OpenStore) -> None:
    async def body(store: ThreadStore) -> None:
        await store.rename("t5", "Trip")

        thread = await store.get("t5")
        assert thread is not None and thread.title == "Trip"

    run(open_store, body)


def test_delete_removes_the_thread(open_store: OpenStore) -> None:
    async def body(store: ThreadStore) -> None:
        await store.touch("t1", "Add 72")
        await store.delete("t1")

        assert await store.get("t1") is None
        assert await store.recent() == []

    run(open_store, body)
