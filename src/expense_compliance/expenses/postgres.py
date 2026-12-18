"""Expense storage in Postgres, for the web API. Plain SQL on a sync pool: the tools are sync.

Every query is limited to one sandbox: the private copy of the data for one login. The table
comes from `migrations/`; `wiring.py` decides when this store is used.
"""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from expense_compliance.expenses.models import Expense, ExpenseDraft

COLUMNS = tuple(ExpenseDraft.model_fields)
_RETURNING = f"RETURNING id, {', '.join(COLUMNS)}"
_INSERT = (
    f"INSERT INTO expenses (sandbox_id, {', '.join(COLUMNS)}) "
    f"VALUES (%(sandbox_id)s, {', '.join(f'%({c})s' for c in COLUMNS)}) {_RETURNING}"
)


class PostgresExpenseRepository:
    """The expenses of one sandbox."""

    def __init__(self, pool: ConnectionPool, sandbox_id: str) -> None:
        self._pool = pool
        self._sandbox_id = sandbox_id

    def for_employee(self, employee_id: str) -> list[Expense]:
        return self._rows(
            f"SELECT id, {', '.join(COLUMNS)} FROM expenses "
            "WHERE sandbox_id = %s AND employee_id = %s ORDER BY id",
            [self._sandbox_id, employee_id],
        )

    def add(self, draft: ExpenseDraft) -> Expense:
        return self._rows(_INSERT, {**draft.model_dump(), "sandbox_id": self._sandbox_id})[0]

    def delete(self, employee_id: str, ids: Sequence[int]) -> list[Expense]:
        deleted = self._rows(
            "DELETE FROM expenses "
            f"WHERE sandbox_id = %s AND employee_id = %s AND id = ANY(%s) {_RETURNING}",
            [self._sandbox_id, employee_id, list(ids)],
        )
        return sorted(deleted, key=lambda e: e.id)

    def _rows(self, query: str, params: Sequence[Any] | Mapping[str, Any]) -> list[Expense]:
        with self._pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(query, params)
            return [Expense.model_validate(row) for row in cur.fetchall()]


def load_seed_rows(path: Path) -> list[dict[str, Any]]:
    """The seed expenses, checked against the model, without their ids."""
    return [
        Expense.model_validate(row).model_dump(include=set(COLUMNS))
        for row in json.loads(path.read_text())
    ]


async def copy_seed(
    conn: AsyncConnection[Any], sandbox_id: str, rows: list[dict[str, Any]]
) -> None:
    """Insert the seed rows into a sandbox. Each copy gets new ids."""
    insert = _INSERT.removesuffix(f" {_RETURNING}")
    async with conn.cursor() as cur:
        await cur.executemany(insert, [{**row, "sandbox_id": sandbox_id} for row in rows])
