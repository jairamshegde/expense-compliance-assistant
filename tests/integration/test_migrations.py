"""The schema that `alembic upgrade head` creates."""

import psycopg
import pytest


@pytest.mark.db
def test_migration_creates_the_tables(db_url: str) -> None:
    with psycopg.connect(db_url) as conn:
        rows = conn.execute(
            "select table_name from information_schema.tables where table_schema = 'public'"
        ).fetchall()
    tables = {row[0] for row in rows}

    assert {"expenses", "threads", "users", "sandboxes", "usage"} <= tables


@pytest.mark.db
def test_expenses_belong_to_a_sandbox(db_url: str) -> None:
    with psycopg.connect(db_url) as conn:
        rows = conn.execute(
            "select table_name, column_name from information_schema.columns "
            "where table_schema = 'public'"
        ).fetchall()

    assert ("expenses", "sandbox_id") in set(rows)


@pytest.mark.db
def test_threads_have_owners(db_url: str) -> None:
    with psycopg.connect(db_url) as conn:
        rows = conn.execute(
            "select table_name, column_name from information_schema.columns "
            "where table_schema = 'public'"
        ).fetchall()

    assert {("threads", "sid"), ("threads", "employee_id")} <= set(rows)
