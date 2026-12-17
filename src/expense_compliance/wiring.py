"""Builds the app and its run context from settings, for the terminal and web clients.

The one place that picks implementations: JSON and memory by default, Postgres for the web API
when `DATABASE_URL` is set.
"""

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from psycopg.conninfo import conninfo_to_dict
from psycopg.errors import UndefinedTable

from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.agents.policy.factory import build_policy_agent
from expense_compliance.conversations.store import (
    MemoryThreadStore,
    PostgresThreadStore,
    ThreadStore,
)
from expense_compliance.core.config import DATA_DIR, Settings
from expense_compliance.core.database import Database
from expense_compliance.core.llm import make_chat_model
from expense_compliance.employees.repository import get_employee
from expense_compliance.expenses.postgres import PostgresExpenseRepository, seed_expenses_if_empty
from expense_compliance.expenses.repository import ExpenseRepository, JsonExpenseRepository
from expense_compliance.orchestration.router import make_router
from expense_compliance.orchestration.supervisor import App, build_app

SEED_FILE = DATA_DIR / "seed" / "team_expenses.json"


def seed_if_missing(path: Path, seed: Path = SEED_FILE) -> bool:
    """Start a new store from the team seed data. Returns True if it copied the seed."""
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(seed, path)
    return True


@dataclass
class Storage:
    """Where the web API keeps expenses, conversations and thread titles."""

    checkpointer: BaseCheckpointSaver[Any]
    repo: ExpenseRepository
    threads: ThreadStore
    description: str
    database: Database | None = None

    async def open(self) -> None:
        """Connect, and fill an empty expense table from the seed data."""
        if self.database:
            await self.database.open()
            try:
                seed_expenses_if_empty(self.database.pool, SEED_FILE)
            except UndefinedTable as e:
                raise RuntimeError(
                    "The database has no expenses table. Run `alembic upgrade head`, then start "
                    "the API again."
                ) from e

    async def close(self) -> None:
        if self.database:
            await self.database.close()


def make_storage(settings: Settings) -> Storage:
    """Postgres when `database_url` is set, else the JSON file and memory. Connects nothing.

    With Postgres, call it inside the event loop that will run the app.
    """
    if settings.database_url:
        db = Database(settings.database_url)
        return Storage(
            checkpointer=db.checkpointer,
            repo=PostgresExpenseRepository(db.pool),
            threads=PostgresThreadStore(db.apool),
            description=_describe_postgres(settings.database_url),
            database=db,
        )
    seed_if_missing(settings.expenses_file)
    return Storage(
        checkpointer=InMemorySaver(),
        repo=JsonExpenseRepository(settings.expenses_file),
        threads=MemoryThreadStore(),
        description=f"JSON file {settings.expenses_file}, conversations in memory",
    )


def _describe_postgres(url: str) -> str:
    """Host, port and database name: never the password."""
    parts = conninfo_to_dict(url)
    return f"Postgres at {parts.get('host')}:{parts.get('port', 5432)}/{parts.get('dbname')}"


def build_from_settings(
    settings: Settings, checkpointer: BaseCheckpointSaver[Any], repo: ExpenseRepository
) -> tuple[App, AgentContext]:
    """The app for the configured employee, on the given stores."""
    employee = get_employee(settings.current_employee_id)
    agent_llm = make_chat_model(settings)
    # Structured output: DeepSeek runs with thinking off for the router and policy answers.
    structured_llm = make_chat_model(settings, for_routing=True)
    policy = build_policy_agent(settings, structured_llm)
    app = build_app(agent_llm, make_router(structured_llm), checkpointer, policy)
    context = AgentContext(employee=employee, repo=repo)
    return app, context
