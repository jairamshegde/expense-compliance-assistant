"""Runs migrations against `sqlalchemy.url` when set (tests), else `DATABASE_URL`."""

import os

from alembic import context
from dotenv import load_dotenv
from sqlalchemy import create_engine

config = context.config
target_metadata = None


def database_url() -> str:
    url = config.get_main_option("sqlalchemy.url")
    if not url:
        load_dotenv()
        url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("Set DATABASE_URL in .env to run migrations.")
    # SQLAlchemy needs the driver named; psycopg 3 is the one installed.
    return url.replace("postgresql://", "postgresql+psycopg://", 1)


def run_migrations_online() -> None:
    engine = create_engine(database_url())
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run_migrations_online()
