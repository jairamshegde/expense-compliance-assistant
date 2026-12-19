"""The thread store contract, run on the in-memory store and on Postgres.

A Postgres async pool must open inside the event loop that uses it, so each test runs one
`async def` with `asyncio.run`, and the fixture hands out a factory instead of a store.
"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass

import pytest
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from expense_compliance.conversations.store import (
    MemoryThreadStore,
    Owner,
    PostgresThreadStore,
    ThreadStore,
)
from tests.conftest import make_sandbox


@dataclass(frozen=True)
class Owners:
    a: Owner  # Sandbox A, E1001.
    b: Owner  # Sandbox B, E1001.
    a2: Owner  # Sandbox A, E1002.


OpenStore = Callable[[], AbstractAsyncContextManager[ThreadStore]]
Body = Callable[[ThreadStore, Owners], Awaitable[None]]


@pytest.fixture(params=["memory", pytest.param("postgres", marks=pytest.mark.db)])
def store_and_owners(request: pytest.FixtureRequest) -> tuple[OpenStore, Owners]:
    if request.param == "memory":

        @asynccontextmanager
        async def memory() -> AsyncIterator[ThreadStore]:
            yield MemoryThreadStore()

        return memory, Owners(Owner("sa", "E1001"), Owner("sb", "E1001"), Owner("sa", "E1002"))

    url: str = request.getfixturevalue("db_url")
    sid_a, sid_b = make_sandbox(url), make_sandbox(url)

    @asynccontextmanager
    async def postgres() -> AsyncIterator[ThreadStore]:
        # Dict rows, like the app's pool (core/database.py).
        async with AsyncConnectionPool(
            url, min_size=1, max_size=2, kwargs={"row_factory": dict_row}
        ) as pool:
            yield PostgresThreadStore(pool)

    return postgres, Owners(Owner(sid_a, "E1001"), Owner(sid_b, "E1001"), Owner(sid_a, "E1002"))


def run(store_and_owners: tuple[OpenStore, Owners], body: Body) -> None:
    open_store, owners = store_and_owners

    async def main() -> None:
        async with open_store() as store:
            await body(store, owners)

    asyncio.run(main())


def test_touch_creates_then_keeps_title(store_and_owners: tuple[OpenStore, Owners]) -> None:
    async def body(store: ThreadStore, o: Owners) -> None:
        await store.touch(o.a, "t1", "Add 72 for dinner")
        await store.touch(o.a, "t1", "Other")

        thread = await store.get(o.a, "t1")
        assert thread is not None and thread.title == "Add 72 for dinner"

    run(store_and_owners, body)


def test_touch_without_title_does_not_create(store_and_owners: tuple[OpenStore, Owners]) -> None:
    async def body(store: ThreadStore, o: Owners) -> None:
        await store.touch(o.a, "t9")

        assert await store.get(o.a, "t9") is None

    run(store_and_owners, body)


def test_recent_is_newest_first(store_and_owners: tuple[OpenStore, Owners]) -> None:
    async def body(store: ThreadStore, o: Owners) -> None:
        await store.touch(o.a, "t1", "First")
        await store.touch(o.a, "t2", "Second")
        await store.touch(o.a, "t1")

        assert [t.thread_id for t in await store.recent(o.a)] == ["t1", "t2"]

    run(store_and_owners, body)


def test_rename_survives_a_later_touch(store_and_owners: tuple[OpenStore, Owners]) -> None:
    async def body(store: ThreadStore, o: Owners) -> None:
        await store.touch(o.a, "t1", "Add 72")
        await store.rename(o.a, "t1", "Dinner")
        await store.touch(o.a, "t1", "Add 72")

        thread = await store.get(o.a, "t1")
        assert thread is not None and thread.title == "Dinner"

    run(store_and_owners, body)


def test_rename_creates_a_missing_thread(store_and_owners: tuple[OpenStore, Owners]) -> None:
    async def body(store: ThreadStore, o: Owners) -> None:
        await store.rename(o.a, "t5", "Trip")

        thread = await store.get(o.a, "t5")
        assert thread is not None and thread.title == "Trip"

    run(store_and_owners, body)


def test_delete_removes_the_thread(store_and_owners: tuple[OpenStore, Owners]) -> None:
    async def body(store: ThreadStore, o: Owners) -> None:
        await store.touch(o.a, "t1", "Add 72")
        await store.delete(o.a, "t1")

        assert await store.get(o.a, "t1") is None
        assert await store.recent(o.a) == []

    run(store_and_owners, body)


def test_other_owner_sees_nothing(store_and_owners: tuple[OpenStore, Owners]) -> None:
    async def body(store: ThreadStore, o: Owners) -> None:
        await store.touch(o.a, "t1", "Add 72")

        assert await store.get(o.b, "t1") is None
        assert await store.recent(o.b) == []
        await store.rename(o.b, "t1", "Hijacked")
        await store.delete(o.b, "t1")
        thread = await store.get(o.a, "t1")
        assert thread is not None and thread.title == "Add 72"

    run(store_and_owners, body)


def test_touch_never_takes_over_a_thread(store_and_owners: tuple[OpenStore, Owners]) -> None:
    async def body(store: ThreadStore, o: Owners) -> None:
        await store.touch(o.a, "t1", "Add 72")
        await store.touch(o.b, "t1", "Other")

        thread = await store.get(o.a, "t1")
        assert thread is not None and thread.title == "Add 72"
        assert await store.get(o.b, "t1") is None

    run(store_and_owners, body)


def test_employees_in_one_sandbox_are_separate(
    store_and_owners: tuple[OpenStore, Owners],
) -> None:
    async def body(store: ThreadStore, o: Owners) -> None:
        await store.touch(o.a, "t1", "Add 72")

        assert await store.get(o.a2, "t1") is None
        assert await store.recent(o.a2) == []

    run(store_and_owners, body)


def test_delete_sandbox_returns_its_thread_ids(
    store_and_owners: tuple[OpenStore, Owners],
) -> None:
    async def body(store: ThreadStore, o: Owners) -> None:
        await store.touch(o.a, "t1", "One")
        await store.touch(o.a2, "t2", "Two")
        await store.touch(o.b, "t3", "Three")

        assert sorted(await store.delete_sandbox(o.a.sid)) == ["t1", "t2"]
        assert await store.recent(o.a) == []
        assert await store.recent(o.a2) == []
        assert [t.thread_id for t in await store.recent(o.b)] == ["t3"]

    run(store_and_owners, body)


def test_touch_stores_the_provider(store_and_owners: tuple[OpenStore, Owners]) -> None:
    async def body(store: ThreadStore, o: Owners) -> None:
        await store.touch(o.a, "t1", "hi", provider="fallback")
        await store.touch(o.a, "t2", "hello")

        first, second = await store.get(o.a, "t1"), await store.get(o.a, "t2")
        assert first is not None and first.provider == "fallback"
        assert second is not None and second.provider == "primary"

    run(store_and_owners, body)


def test_touch_never_changes_the_provider(store_and_owners: tuple[OpenStore, Owners]) -> None:
    async def body(store: ThreadStore, o: Owners) -> None:
        await store.touch(o.a, "t1", "hi", provider="fallback")
        await store.touch(o.a, "t1", "hi", provider="primary")
        await store.touch(o.a, "t1")

        thread = await store.get(o.a, "t1")
        assert thread is not None and thread.provider == "fallback"

    run(store_and_owners, body)
