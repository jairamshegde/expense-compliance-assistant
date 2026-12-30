"""Builds the app and its stores from settings, for the terminal and web clients.

The one place that picks implementations: the terminal client uses the JSON file and memory;
the web API uses Postgres and refuses to start without it.
"""

import dataclasses
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from psycopg.conninfo import conninfo_to_dict
from psycopg.errors import UndefinedColumn, UndefinedTable
from psycopg_pool import ConnectionPool

from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.agents.policy.factory import build_policy_agent
from expense_compliance.approvals.store import ApprovalLog, PostgresApprovalLog
from expense_compliance.auth.store import PostgresUserStore, UserStore
from expense_compliance.conversations.store import PostgresThreadStore, ThreadStore
from expense_compliance.core.config import DATA_DIR, TIER_LIMITS, TIERS, Settings, graph_key
from expense_compliance.core.database import Database
from expense_compliance.core.llm import make_chat_model
from expense_compliance.employees.repository import get_employee
from expense_compliance.expenses.postgres import PostgresExpenseRepository, load_seed_rows
from expense_compliance.expenses.repository import ExpenseRepository
from expense_compliance.limits.store import PostgresUsageStore, UsageStore
from expense_compliance.orchestration.router import make_router
from expense_compliance.orchestration.supervisor import App, build_app
from expense_compliance.sandboxes.store import PostgresSandboxStore, SandboxStore

SEED_FILE = DATA_DIR / "seed" / "team_expenses.json"
MIN_JWT_SECRET = 32


def seed_if_missing(path: Path, seed: Path = SEED_FILE) -> bool:
    """Start a new store from the team seed data. Returns True if it copied the seed."""
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(seed, path)
    return True


@dataclass
class Storage:
    """Where the web API keeps users, sandboxes, expenses, conversations, titles, usage and
    delete decisions."""

    checkpointer: BaseCheckpointSaver[Any]
    expenses_for: Callable[[str], ExpenseRepository]  # A sandbox id gives its expenses.
    approvals_for: Callable[[str], ApprovalLog]  # And its delete decisions.
    threads: ThreadStore
    users: UserStore
    sandboxes: SandboxStore
    usage: UsageStore
    description: str
    database: Database

    async def open(self) -> None:
        """Connect, and check that the migrations have run."""
        await self.database.open()
        try:
            check_tables(self.database.pool)
        except (UndefinedTable, UndefinedColumn) as e:
            raise RuntimeError(
                "The database is missing tables. Run `alembic upgrade head`, then start the API "
                "again."
            ) from e

    async def close(self) -> None:
        await self.database.close()


def make_storage(settings: Settings) -> Storage:
    """The Postgres stores. Connects nothing; call it inside the event loop that runs the app."""
    if not settings.database_url:
        raise RuntimeError(
            "Set DATABASE_URL: the web API keeps users, expenses and conversations in Postgres."
        )
    db = Database(settings.database_url)
    return Storage(
        checkpointer=db.checkpointer,
        expenses_for=lambda sid: PostgresExpenseRepository(db.pool, sid),
        approvals_for=lambda sid: PostgresApprovalLog(db.pool, sid),
        threads=PostgresThreadStore(db.apool),
        users=PostgresUserStore(db.apool),
        sandboxes=PostgresSandboxStore(db.apool, load_seed_rows(SEED_FILE)),
        usage=PostgresUsageStore(db.apool),
        description=_describe_postgres(settings.database_url),
        database=db,
    )


def check_tables(pool: ConnectionPool) -> None:
    """Raises UndefinedTable or UndefinedColumn when the newest migration is missing."""
    with pool.connection() as conn:
        conn.execute("SELECT decided_at FROM approvals LIMIT 0")


def require_jwt_secret(settings: Settings) -> str:
    """The secret that signs login tokens. A missing or short one stops startup."""
    secret = settings.jwt_secret
    if not secret or len(secret) < MIN_JWT_SECRET:
        raise RuntimeError(
            "Set JWT_SECRET to a random string of at least 32 characters: "
            'python -c "import secrets; print(secrets.token_urlsafe(32))"'
        )
    return secret


def _describe_postgres(url: str) -> str:
    """Host, port and database name: never the password."""
    parts = conninfo_to_dict(url)
    return f"Postgres at {parts.get('host')}:{parts.get('port', 5432)}/{parts.get('dbname')}"


def build_graph(settings: Settings, checkpointer: BaseCheckpointSaver[Any]) -> App:
    """The supervisor graph and its agents, on the given checkpointer."""
    agent_llm = make_chat_model(settings)
    # Structured output: DeepSeek runs with thinking off for the router and policy answers.
    structured_llm = make_chat_model(settings, for_routing=True)
    policy = build_policy_agent(settings, structured_llm)
    return build_app(agent_llm, make_router(structured_llm), checkpointer, policy)


def tier_settings(settings: Settings, tier: str) -> Settings:
    """The settings for one tier's model: its provider, model, key and limits.

    No fallback to the main key: each tier spends from its own OpenAI project. With DeepSeek,
    the main OpenAI key stays for embeddings only.
    """
    provider, model, api_key = settings.tier_models.get(tier, ("openai", None, None))
    suffix = tier.upper()
    if not model:
        raise RuntimeError(f"Set MODEL_{suffix}.")
    if not api_key:
        raise RuntimeError(f"Set API_KEY_{suffix}.")
    return _model_settings(settings, tier, provider, model, api_key)


def fallback_settings(settings: Settings) -> Settings | None:
    """The presenter's fallback model with the presenter's limits, or None when unset.
    It spends from its own key, never the presenter's or the main one."""
    if settings.presenter_fallback is None:
        return None
    provider, model, api_key = settings.presenter_fallback
    return _model_settings(settings, "presenter", provider, model, api_key)


def _model_settings(
    settings: Settings, tier: str, provider: str, model: str, api_key: str
) -> Settings:
    limits = TIER_LIMITS[tier]
    return dataclasses.replace(
        settings,
        llm_provider=provider,
        model=model,
        openai_api_key=api_key if provider == "openai" else settings.openai_api_key,
        deepseek_api_key=api_key if provider == "deepseek" else None,
        reasoning_effort=limits.reasoning_effort,
        max_output_tokens=limits.max_output_tokens,
    )


def build_graphs(settings: Settings, checkpointer: BaseCheckpointSaver[Any]) -> dict[str, App]:
    """One graph per tier, plus the presenter's fallback when it is configured, all on the same
    checkpointer. Every tier is checked before any is built, so a missing key stops startup with
    one clear message."""
    per_tier = {tier: tier_settings(settings, tier) for tier in TIERS}
    if fallback := fallback_settings(settings):
        per_tier[graph_key("presenter", "fallback")] = fallback
    return {key: build_graph(s, checkpointer) for key, s in per_tier.items()}


def build_from_settings(
    settings: Settings, checkpointer: BaseCheckpointSaver[Any], repo: ExpenseRepository
) -> tuple[App, AgentContext]:
    """The app for the configured employee, on the given stores. For the terminal client."""
    employee = get_employee(settings.current_employee_id)
    return build_graph(settings, checkpointer), AgentContext(employee=employee, repo=repo)
