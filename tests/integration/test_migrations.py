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

    assert {"expenses", "threads"} <= tables
    assert "users" not in tables
