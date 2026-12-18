"""The users table: read by the API, written by `scripts/seed_users.py`."""

from typing import Any, Literal, Protocol

import psycopg
from psycopg import AsyncConnection
from psycopg.rows import DictRow, class_row
from psycopg_pool import AsyncConnectionPool

from expense_compliance.auth.models import Tier, User
from expense_compliance.auth.passwords import hash_password, verify_password

_COLUMNS = "id, username, password_hash, tier, employee_id, token_version"


class UserStore(Protocol):
    async def get(self, user_id: int) -> User | None: ...

    async def by_username(self, username: str) -> User | None: ...


class PostgresUserStore:
    def __init__(self, pool: AsyncConnectionPool[AsyncConnection[DictRow]]) -> None:
        self._pool = pool

    async def get(self, user_id: int) -> User | None:
        return await self._one("id = %s", user_id)

    async def by_username(self, username: str) -> User | None:
        return await self._one("username = %s", username)

    async def _one(self, where: str, value: int | str) -> User | None:
        async with self._pool.connection() as conn:
            cur = conn.cursor(row_factory=class_row(User))
            await cur.execute(f"SELECT {_COLUMNS} FROM users WHERE {where}", (value,))
            return await cur.fetchone()


def upsert_user(
    conn: psycopg.Connection[Any], username: str, password: str, tier: Tier, employee_id: str
) -> Literal["created", "updated", "unchanged"]:
    """Create the account, or update it and end its sessions when anything changed."""
    row = conn.execute(
        "SELECT password_hash, tier, employee_id FROM users WHERE username = %s", (username,)
    ).fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, tier, employee_id) "
            "VALUES (%s, %s, %s, %s)",
            (username, hash_password(password), tier, employee_id),
        )
        conn.commit()
        return "created"
    old_hash, old_tier, old_employee = row
    if verify_password(old_hash, password) and (old_tier, old_employee) == (tier, employee_id):
        return "unchanged"
    conn.execute(
        "UPDATE users SET password_hash = %s, tier = %s, employee_id = %s, "
        "token_version = token_version + 1 WHERE username = %s",
        (hash_password(password), tier, employee_id, username),
    )
    conn.commit()
    return "updated"
