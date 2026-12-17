"""Which stores the web API gets, with and without a database."""

import asyncio
import dataclasses
from pathlib import Path

import psycopg
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from expense_compliance.conversations.store import MemoryThreadStore, PostgresThreadStore
from expense_compliance.core.config import Settings
from expense_compliance.expenses.postgres import PostgresExpenseRepository
from expense_compliance.expenses.repository import JsonExpenseRepository
from expense_compliance.wiring import Storage, make_storage

# Nothing listens here, so the test fails if make_storage tries to connect.
UNREACHABLE_URL = "postgresql://expense:expense@localhost:1/expense"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        llm_provider="openai",
        model=None,
        reasoning_effort="medium",
        openai_api_key=None,
        deepseek_api_key=None,
        current_employee_id="E1001",
        expenses_file=tmp_path / "expenses.json",
    )


def test_storage_without_a_database_uses_json_and_memory(settings: Settings) -> None:
    storage = make_storage(settings)

    assert isinstance(storage.repo, JsonExpenseRepository)
    assert isinstance(storage.checkpointer, InMemorySaver)
    assert isinstance(storage.threads, MemoryThreadStore)
    assert storage.database is None
    assert settings.expenses_file.exists()


def test_storage_with_a_database_opens_nothing(settings: Settings) -> None:
    async def build() -> Storage:
        # The Postgres checkpointer keeps the running loop, so it is built inside one.
        return make_storage(dataclasses.replace(settings, database_url=UNREACHABLE_URL))

    storage = asyncio.run(build())

    assert isinstance(storage.repo, PostgresExpenseRepository)
    assert isinstance(storage.checkpointer, AsyncPostgresSaver)
    assert isinstance(storage.threads, PostgresThreadStore)
    assert storage.database is not None
    assert not settings.expenses_file.exists()


def test_storage_without_a_database_says_where_it_keeps_data(settings: Settings) -> None:
    storage = make_storage(settings)

    assert str(settings.expenses_file) in storage.description
    assert "memory" in storage.description


def test_storage_with_a_database_names_it_without_the_password(settings: Settings) -> None:
    async def build() -> Storage:
        return make_storage(dataclasses.replace(settings, database_url=UNREACHABLE_URL))

    storage = asyncio.run(build())

    assert storage.description == "Postgres at localhost:1/expense"
    assert "expense:expense" not in storage.description


class _OpenedDatabase:
    """Connects to nothing; the seed step is replaced in the test."""

    pool = None

    async def open(self) -> None:
        pass


def test_open_without_migrations_says_to_run_them(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing_table(*_: object) -> bool:
        raise psycopg.errors.UndefinedTable('relation "expenses" does not exist')

    monkeypatch.setattr("expense_compliance.wiring.seed_expenses_if_empty", missing_table)
    storage = dataclasses.replace(make_storage(settings), database=_OpenedDatabase())  # type: ignore[arg-type]

    with pytest.raises(RuntimeError, match="alembic upgrade head"):
        asyncio.run(storage.open())
