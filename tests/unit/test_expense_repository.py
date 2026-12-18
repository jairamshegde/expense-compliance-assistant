"""The expense storage contract, run on the JSON file store and on Postgres."""

import datetime as dt
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from psycopg_pool import ConnectionPool

from expense_compliance.expenses.models import ExpenseDraft
from expense_compliance.expenses.postgres import PostgresExpenseRepository
from expense_compliance.expenses.repository import ExpenseRepository, JsonExpenseRepository
from tests.conftest import make_sandbox

# Opens another repository on the same storage, to check that data persists.
Reopen = Callable[[], ExpenseRepository]


def draft(employee_id: str = "E1001", amount: float = 18.0) -> ExpenseDraft:
    return ExpenseDraft(
        employee_id=employee_id,
        amount=amount,
        category="meals",
        description="lunch",
        date=dt.date(2026, 11, 2),
        city="Chicago",
        attendees=1,
        has_receipt=False,
        submitted_on=dt.date(2026, 11, 2),
    )


@pytest.fixture
def pool(db_url: str) -> Iterator[ConnectionPool]:
    with ConnectionPool(db_url, min_size=1, max_size=2) as pool:
        yield pool


@pytest.fixture(params=["json", pytest.param("postgres", marks=pytest.mark.db)])
def reopen(request: pytest.FixtureRequest, tmp_path: Path) -> Reopen:
    if request.param == "json":
        return lambda: JsonExpenseRepository(tmp_path / "expenses.json")
    pool = request.getfixturevalue("pool")
    sid = make_sandbox(request.getfixturevalue("db_url"))
    return lambda: PostgresExpenseRepository(pool, sid)


def test_new_store_is_empty(reopen: Reopen) -> None:
    assert reopen().for_employee("E1001") == []


def test_add_assigns_ids_across_employees_and_persists(reopen: Reopen) -> None:
    repo = reopen()

    first = repo.add(draft("E1001"))
    second = repo.add(draft("E1002", amount=12.35))

    assert (first.id, second.id) == (1, 2)
    assert reopen().for_employee("E1001") == [first]
    assert reopen().for_employee("E1002") == [second]


def test_delete_removes_only_the_employees_own_expenses(reopen: Reopen) -> None:
    repo = reopen()
    mine = repo.add(draft("E1001"))
    theirs = repo.add(draft("E1002"))

    deleted = repo.delete("E1001", [mine.id, theirs.id, 999])

    assert deleted == [mine]
    assert repo.for_employee("E1001") == []
    assert repo.for_employee("E1002") == [theirs]


# Postgres sandboxes


@pytest.mark.db
def test_sandboxes_are_isolated(pool: ConnectionPool, db_url: str) -> None:
    a = PostgresExpenseRepository(pool, make_sandbox(db_url))
    b = PostgresExpenseRepository(pool, make_sandbox(db_url))

    added = a.add(draft())

    assert b.for_employee("E1001") == []
    assert a.for_employee("E1001") == [added]


@pytest.mark.db
def test_delete_ignores_other_sandboxes(pool: ConnectionPool, db_url: str) -> None:
    a = PostgresExpenseRepository(pool, make_sandbox(db_url))
    b = PostgresExpenseRepository(pool, make_sandbox(db_url))
    mine = a.add(draft())

    assert b.delete("E1001", [mine.id]) == []
    assert a.for_employee("E1001") == [mine]
