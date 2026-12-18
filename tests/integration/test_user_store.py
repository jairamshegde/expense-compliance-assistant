"""The users table: the seed upsert and the store the API reads it through."""

import asyncio

import psycopg
import pytest
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

from expense_compliance.auth.models import User
from expense_compliance.auth.passwords import verify_password
from expense_compliance.auth.store import PostgresUserStore, upsert_user

pytestmark = pytest.mark.db


def _version(db_url: str, username: str) -> int:
    with psycopg.connect(db_url) as conn:
        row = conn.execute(
            "SELECT token_version FROM users WHERE username = %s", (username,)
        ).fetchone()
    assert row is not None
    return int(row[0])


def test_upsert_creates_then_leaves_unchanged(db_url: str) -> None:
    with psycopg.connect(db_url) as conn:
        first = upsert_user(conn, "demo", "demo-password-1", "demo", "E1001")
        second = upsert_user(conn, "demo", "demo-password-1", "demo", "E1001")

    assert (first, second) == ("created", "unchanged")
    assert _version(db_url, "demo") == 0


def test_new_password_bumps_the_version(db_url: str) -> None:
    with psycopg.connect(db_url) as conn:
        upsert_user(conn, "demo", "demo-password-1", "demo", "E1001")
        result = upsert_user(conn, "demo", "demo-password-2", "demo", "E1001")
        row = conn.execute("SELECT password_hash FROM users WHERE username = 'demo'").fetchone()

    assert result == "updated"
    assert _version(db_url, "demo") == 1
    assert row is not None and verify_password(row[0], "demo-password-2")


def test_store_reads_by_username_and_id(db_url: str) -> None:
    with psycopg.connect(db_url) as conn:
        upsert_user(conn, "demo", "demo-password-1", "demo", "E1001")

    async def read() -> tuple[User | None, User | None, User | None, User | None]:
        pool: AsyncConnectionPool[AsyncConnection[DictRow]] = AsyncConnectionPool(
            db_url, open=False, kwargs={"row_factory": dict_row}
        )
        await pool.open()
        try:
            store = PostgresUserStore(pool)
            by_name = await store.by_username("demo")
            assert by_name is not None
            return (
                by_name,
                await store.get(by_name.id),
                await store.by_username("nobody"),
                (await store.get(999)),
            )
        finally:
            await pool.close()

    by_name, by_id, missing_name, missing_id = asyncio.run(read())

    assert by_name == by_id
    assert by_name is not None and by_name.tier == "demo" and by_name.employee_id == "E1001"
    assert missing_name is None and missing_id is None
