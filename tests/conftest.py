"""Shared fixtures. `db` tests run against TEST_DATABASE_URL and skip without it."""

import os
import uuid
from collections.abc import Iterator

import psycopg
import pytest
from alembic import command
from alembic.config import Config

import evals  # noqa: F401  Sets DeepEval's settings before any test imports it.
from expense_compliance.core.config import ROOT

CHECKPOINT_TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes")


@pytest.fixture(scope="session")
def migrated_db_url() -> str:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run db tests.")
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "head")
    return url


@pytest.fixture
def db_url(migrated_db_url: str) -> Iterator[str]:
    """An empty, migrated test database. Tables are truncated, never the real database's."""
    with psycopg.connect(migrated_db_url, autocommit=True) as conn:
        present = {
            row[0]
            for row in conn.execute(
                "select table_name from information_schema.tables where table_schema = 'public'"
            )
        }
        tables = [
            "approvals",
            "usage",
            "expenses",
            "threads",
            "sandboxes",
            "users",
            *(t for t in CHECKPOINT_TABLES if t in present),
        ]
        conn.execute(f"TRUNCATE {', '.join(tables)} RESTART IDENTITY")
    yield migrated_db_url


def make_sandbox(db_url: str, username: str = "demo") -> str:
    """A sandbox row (and its user, if missing) for db tests. Returns the sid."""
    sid = str(uuid.uuid4())
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO users (username, password_hash, tier, employee_id) "
            "VALUES (%s, 'x', 'demo', 'E1001') ON CONFLICT (username) DO NOTHING",
            (username,),
        )
        conn.execute(
            "INSERT INTO sandboxes (sid, user_id, ip_hash) "
            "SELECT %s, id, 'test' FROM users WHERE username = %s",
            (sid, username),
        )
    return sid
