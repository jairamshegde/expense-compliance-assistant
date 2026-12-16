"""Expense storage in Postgres, for the web API. Plain SQL on a sync pool: the tools are sync.

The table comes from `migrations/`. `wiring.py` decides when this store is used.
"""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from expense_compliance.expenses.models import Expense, ExpenseDraft

COLUMNS = tuple(ExpenseDraft.model_fields)
_INSERT = (
    f"INSERT INTO expenses ({', '.join(COLUMNS)}) "
    f"VALUES ({', '.join(f'%({c})s' for c in COLUMNS)}) RETURNING *"
)


class PostgresExpenseRepository:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def for_employee(self, employee_id: str) -> list[Expense]:
        return self._rows(
            "SELECT * FROM expenses WHERE employee_id = %s ORDER BY id", [employee_id]
        )

    def add(self, draft: ExpenseDraft) -> Expense:
        return self._rows(_INSERT, draft.model_dump())[0]

    def delete(self, employee_id: str, ids: Sequence[int]) -> list[Expense]:
        deleted = self._rows(
            "DELETE FROM expenses WHERE employee_id = %s AND id = ANY(%s) RETURNING *",
            [employee_id, list(ids)],
        )
        return sorted(deleted, key=lambda e: e.id)

    def _rows(self, query: str, params: Sequence[Any] | Mapping[str, Any]) -> list[Expense]:
        with self._pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(query, params)
            return [Expense.model_validate(row) for row in cur.fetchall()]


def seed_expenses_if_empty(pool: ConnectionPool, seed: Path) -> bool:
    """Load the team seed data into an empty table, keeping its ids. Returns True if it did.

    The ids are inserted as given, so the identity sequence is moved past them afterwards.
    """
    rows = [Expense.model_validate(row).model_dump() for row in json.loads(seed.read_text())]
    columns = ("id", *COLUMNS)
    insert = (
        f"INSERT INTO expenses ({', '.join(columns)}) OVERRIDING SYSTEM VALUE "
        f"VALUES ({', '.join(f'%({c})s' for c in columns)})"
    )
    with pool.connection() as conn:
        # Lock first, so two API processes starting together cannot both seed.
        conn.execute("LOCK TABLE expenses IN EXCLUSIVE MODE")
        if conn.execute("SELECT EXISTS (SELECT 1 FROM expenses)").fetchone() == (True,):
            return False
        with conn.cursor() as cur:
            cur.executemany(insert, rows)
        conn.execute(
            "SELECT setval(pg_get_serial_sequence('expenses', 'id'), (SELECT max(id) FROM expenses))"
        )
    return True
