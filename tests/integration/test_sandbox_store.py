"""Creating and refilling sandboxes in Postgres."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from psycopg_pool import AsyncConnectionPool

from expense_compliance.expenses.postgres import load_seed_rows
from expense_compliance.sandboxes.store import PostgresSandboxStore
from expense_compliance.wiring import SEED_FILE
from tests.conftest import make_sandbox

pytestmark = pytest.mark.db
SEED_ROWS = load_seed_rows(SEED_FILE)


def run(db_url: str, body: Callable[[PostgresSandboxStore], Awaitable[None]]) -> None:
    async def main() -> None:
        async with AsyncConnectionPool(db_url, min_size=1, max_size=2) as pool:
            await body(PostgresSandboxStore(pool, SEED_ROWS))

    asyncio.run(main())


def user_id(db_url: str) -> int:
    make_sandbox(db_url)  # Creates the demo user.
    with psycopg.connect(db_url) as conn:
        row = conn.execute("SELECT id FROM users WHERE username = 'demo'").fetchone()
    assert row is not None
    return int(row[0])


def count(db_url: str, sid: str, employee_id: str | None = None) -> int:
    query = "SELECT count(*) FROM expenses WHERE sandbox_id = %s"
    params: list[str] = [sid]
    if employee_id:
        query += " AND employee_id = %s"
        params.append(employee_id)
    with psycopg.connect(db_url) as conn:
        row = conn.execute(query, params).fetchone()
    assert row is not None
    return int(row[0])


def ids(db_url: str, sid: str) -> set[int]:
    with psycopg.connect(db_url) as conn:
        rows = conn.execute("SELECT id FROM expenses WHERE sandbox_id = %s", [sid]).fetchall()
    return {int(r[0]) for r in rows}


def test_create_copies_the_seed(db_url: str) -> None:
    uid = user_id(db_url)
    sids: list[str] = []

    async def body(store: PostgresSandboxStore) -> None:
        sids.append(await store.create(uid, "hash"))

    run(db_url, body)

    assert count(db_url, sids[0]) == 371
    assert count(db_url, sids[0], "E1001") == 76


def test_create_gives_new_ids(db_url: str) -> None:
    uid = user_id(db_url)
    sids: list[str] = []

    async def body(store: PostgresSandboxStore) -> None:
        sids.append(await store.create(uid, "hash"))
        sids.append(await store.create(uid, "hash"))

    run(db_url, body)

    assert sids[0] != sids[1]
    assert not ids(db_url, sids[0]) & ids(db_url, sids[1])


def test_refill_restores_the_seed_and_keeps_the_sid(db_url: str) -> None:
    uid = user_id(db_url)
    sids: list[str] = []

    async def create(store: PostgresSandboxStore) -> None:
        sids.extend([await store.create(uid, "hash"), await store.create(uid, "hash")])

    run(db_url, create)
    mine, other = sids
    with psycopg.connect(db_url) as conn:
        conn.execute("DELETE FROM expenses WHERE sandbox_id = %s AND employee_id = 'E1001'", [mine])

    async def refill(store: PostgresSandboxStore) -> None:
        await store.refill(mine)

    run(db_url, refill)

    assert count(db_url, mine) == 371
    assert count(db_url, other) == 371
    with psycopg.connect(db_url) as conn:
        assert conn.execute("SELECT 1 FROM sandboxes WHERE sid = %s", [mine]).fetchone()


def test_logins_today_counts_one_network(db_url: str) -> None:
    uid = user_id(db_url)  # Its sandbox has hash "test".
    today = datetime.now(UTC).date()

    async def body(store: PostgresSandboxStore) -> None:
        for _ in range(3):
            await store.create(uid, "h")
        await store.create(uid, "g")
        old = await store.create(uid, "h")
        with psycopg.connect(db_url, autocommit=True) as conn:
            conn.execute(
                "UPDATE sandboxes SET created_at = now() - interval '1 day' WHERE sid = %s", (old,)
            )

        assert await store.logins_today(uid, "h", today) == 3
        assert await store.logins_today(uid, "g", today) == 1
        assert await store.logins_today(uid, "h", today - timedelta(days=1)) == 1

    run(db_url, body)


def test_latest_is_the_accounts_newest_sandbox(db_url: str) -> None:
    uid = user_id(db_url)
    make_sandbox(db_url, "presenter")  # Another account's sandbox never counts.

    async def body(store: PostgresSandboxStore) -> None:
        newest = await store.create(uid, "hash")
        older = await store.create(uid, "hash")
        with psycopg.connect(db_url, autocommit=True) as conn:
            conn.execute(
                "UPDATE sandboxes SET created_at = now() - interval '1 day' WHERE sid = %s",
                (older,),
            )

        assert await store.latest(uid) == newest
        assert await store.latest(uid + 1000) is None

    run(db_url, body)
