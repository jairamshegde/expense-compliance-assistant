"""Recording usage per session and day in Postgres."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import date, timedelta

import psycopg
import pytest
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from expense_compliance.limits.store import PostgresUsageStore
from tests.conftest import make_sandbox

pytestmark = pytest.mark.db
TODAY = date(2026, 12, 18)
YESTERDAY = TODAY - timedelta(days=1)


def run(db_url: str, body: Callable[[PostgresUsageStore], Awaitable[None]]) -> None:
    async def main() -> None:
        # The app's pool returns rows as dicts.
        async with AsyncConnectionPool(
            db_url, min_size=1, max_size=2, kwargs={"row_factory": dict_row}
        ) as pool:
            await body(PostgresUsageStore(pool))

    asyncio.run(main())


def user_id(db_url: str, username: str) -> int:
    with psycopg.connect(db_url) as conn:
        row = conn.execute("SELECT id FROM users WHERE username = %s", (username,)).fetchone()
    assert row is not None
    return int(row[0])


def test_record_adds_to_the_day(db_url: str) -> None:
    sid = make_sandbox(db_url)
    uid = user_id(db_url, "demo")

    async def body(usage: PostgresUsageStore) -> None:
        await usage.record(sid, uid, TODAY, 1, 100, 20)
        await usage.record(sid, uid, TODAY, 0, 50, 5)
        await usage.record(sid, uid, YESTERDAY, 1, 10, 1)

        assert await usage.tokens_today(uid, TODAY) == 175
        assert await usage.turns(sid) == 2

    run(db_url, body)


def test_tokens_today_is_per_account(db_url: str) -> None:
    demo_sid = make_sandbox(db_url, "demo")
    other_sid = make_sandbox(db_url, "presenter")
    demo, other = user_id(db_url, "demo"), user_id(db_url, "presenter")

    async def body(usage: PostgresUsageStore) -> None:
        await usage.record(demo_sid, demo, TODAY, 1, 100, 0)
        await usage.record(other_sid, other, TODAY, 1, 900, 0)
        await usage.record(demo_sid, demo, YESTERDAY, 1, 5000, 0)

        assert await usage.tokens_today(demo, TODAY) == 100
        assert await usage.tokens_today(other, TODAY) == 900
        assert await usage.turns(make_sandbox(db_url)) == 0

    run(db_url, body)
