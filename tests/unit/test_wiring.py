"""Which stores the web API gets, with and without a database."""

import asyncio
import dataclasses
from pathlib import Path

import psycopg
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from expense_compliance.auth.store import PostgresUserStore
from expense_compliance.conversations.store import PostgresThreadStore
from expense_compliance.core.config import Settings
from expense_compliance.expenses.postgres import PostgresExpenseRepository
from expense_compliance.limits.store import PostgresUsageStore
from expense_compliance.sandboxes.store import PostgresSandboxStore
from expense_compliance.wiring import (
    Storage,
    build_graphs,
    fallback_settings,
    make_storage,
    require_jwt_secret,
    tier_settings,
)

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


def test_storage_requires_a_database(settings: Settings) -> None:
    with pytest.raises(RuntimeError, match="Set DATABASE_URL"):
        make_storage(settings)


def test_storage_with_a_database_opens_nothing(settings: Settings) -> None:
    async def build() -> Storage:
        # The Postgres checkpointer keeps the running loop, so it is built inside one.
        return make_storage(dataclasses.replace(settings, database_url=UNREACHABLE_URL))

    storage = asyncio.run(build())

    assert isinstance(storage.expenses_for("s1"), PostgresExpenseRepository)
    assert isinstance(storage.sandboxes, PostgresSandboxStore)
    assert isinstance(storage.usage, PostgresUsageStore)
    assert isinstance(storage.checkpointer, AsyncPostgresSaver)
    assert isinstance(storage.threads, PostgresThreadStore)
    assert isinstance(storage.users, PostgresUserStore)
    assert not settings.expenses_file.exists()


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


@pytest.mark.parametrize(
    "error",
    [
        psycopg.errors.UndefinedTable('relation "expenses" does not exist'),
        psycopg.errors.UndefinedColumn('column "provider" does not exist'),
    ],
)
def test_open_without_migrations_says_to_run_them(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def missing_table(*_: object) -> bool:
        raise error

    monkeypatch.setattr("expense_compliance.wiring.check_tables", missing_table)

    async def open_storage() -> None:
        storage = make_storage(dataclasses.replace(settings, database_url=UNREACHABLE_URL))
        await dataclasses.replace(storage, database=_OpenedDatabase()).open()  # type: ignore[arg-type]

    with pytest.raises(RuntimeError, match="alembic upgrade head"):
        asyncio.run(open_storage())


@pytest.mark.parametrize("secret", [None, "x" * 31])
def test_jwt_secret_is_required(settings: Settings, secret: str | None) -> None:
    with pytest.raises(RuntimeError, match="Set JWT_SECRET"):
        require_jwt_secret(dataclasses.replace(settings, jwt_secret=secret))


def test_jwt_secret_of_32_characters_is_accepted(settings: Settings) -> None:
    assert require_jwt_secret(dataclasses.replace(settings, jwt_secret="x" * 32)) == "x" * 32


def test_tier_settings_use_the_tier_key(settings: Settings) -> None:
    settings = dataclasses.replace(
        settings,
        openai_api_key="sk-main",
        tier_models={
            "demo": ("openai", "gpt-demo", "sk-demo"),
            "presenter": ("deepseek", "deepseek-pro", "ds-presenter"),
        },
    )

    demo = tier_settings(settings, "demo")
    presenter = tier_settings(settings, "presenter")

    assert (demo.llm_provider, demo.model) == ("openai", "gpt-demo")
    assert demo.openai_api_key == "sk-demo"
    assert demo.deepseek_api_key is None
    assert (demo.reasoning_effort, demo.max_output_tokens) == ("low", 800)
    assert (presenter.llm_provider, presenter.model) == ("deepseek", "deepseek-pro")
    assert presenter.deepseek_api_key == "ds-presenter"
    assert (presenter.reasoning_effort, presenter.max_output_tokens) == ("high", 4000)


@pytest.mark.parametrize(("missing", "message"), [(1, "Set MODEL_DEMO."), (2, "Set API_KEY_DEMO.")])
def test_tier_key_is_required(settings: Settings, missing: int, message: str) -> None:
    demo = ["openai", "gpt-demo", "sk-demo"]
    demo[missing] = None  # type: ignore[call-overload]
    settings = dataclasses.replace(
        settings,
        openai_api_key="sk-main",
        tier_models={"demo": tuple(demo)},  # type: ignore[dict-item]
    )

    with pytest.raises(RuntimeError, match=message):
        tier_settings(settings, "demo")


def test_fallback_settings_use_the_fallback_key(settings: Settings) -> None:
    settings = dataclasses.replace(
        settings,
        openai_api_key="sk-main",
        tier_models={"presenter": ("openai", "gpt-p", "sk-p")},
        presenter_fallback=("deepseek", "ds-pro", "ds-key"),
    )

    fallback = fallback_settings(settings)

    assert fallback is not None
    assert (fallback.llm_provider, fallback.model) == ("deepseek", "ds-pro")
    assert fallback.deepseek_api_key == "ds-key"
    assert fallback.openai_api_key == "sk-main"  # Kept for embeddings.
    assert (fallback.reasoning_effort, fallback.max_output_tokens) == ("high", 4000)


def test_fallback_settings_none_when_unset(settings: Settings) -> None:
    assert fallback_settings(settings) is None


def test_build_graphs_adds_the_presenter_fallback(settings: Settings) -> None:
    settings = dataclasses.replace(
        settings,
        openai_api_key="sk-main",
        tier_models={
            "demo": ("openai", "gpt-demo", "sk-demo"),
            "presenter": ("openai", "gpt-p", "sk-p"),
        },
        presenter_fallback=("deepseek", "ds-pro", "ds-key"),
    )

    graphs = build_graphs(settings, InMemorySaver())

    assert set(graphs) == {"demo", "presenter", "presenter:fallback"}


def test_build_graphs_without_the_main_openai_key(settings: Settings) -> None:
    # Production leaves OPENAI_API_KEY unset: each tier spends from its own key.
    settings = dataclasses.replace(
        settings,
        openai_api_key=None,
        tier_models={
            "demo": ("openai", "gpt-demo", "sk-demo"),
            "presenter": ("openai", "gpt-p", "sk-p"),
        },
    )

    assert set(build_graphs(settings, InMemorySaver())) == {"demo", "presenter"}
