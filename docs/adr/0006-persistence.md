# ADR-0006: Persistence

Status: Accepted · Date: 2026-12-16

## Context

The web API kept conversations in an in-memory checkpointer and their titles in a dict, so a
restart lost every conversation and every delete waiting for approval. Expenses lived in a JSON
file, which one process can write safely but two cannot.

The terminal client, the evals and the offline tests must keep running without a database. The
expense tools are sync functions; LangGraph's Postgres checkpointer is async only. M3.4 adds
users, sandboxes and usage limits, and M4 an approval audit trail, so the schema will grow.

## Options

| Option | How | Problem |
|---|---|---|
| ORM (SQLAlchemy models) | Mapped classes for each table, sessions in the services | A second model of each table next to the Pydantic models, and a session layer the three queries per store do not need |
| **Plain SQL with psycopg 3** | Hand-written queries in each store, Pydantic models for the rows | Column lists are kept in step with the models by hand |
| Postgres always | One code path | Every test, eval and terminal session needs a running database |

## Decision

**Plain SQL, and Postgres only when `DATABASE_URL` is set.** Without it, nothing changes: the JSON
file and memory serve the terminal client, the evals and the offline tests. The web API uses
Postgres when the variable is set. `wiring.py` is still the only place that picks.

**Two tables now: `expenses` and `threads`.** `users`, `sandboxes` and `usage` come with
authentication in M3.4, and `approvals` with the audit trail in M4. A table arrives with the code
that uses it.

**Alembic owns our tables; LangGraph owns its own.** Migrations in `migrations/` are hand-written
SQL, so the schema reads as SQL. `AsyncPostgresSaver.setup()` creates and upgrades the checkpoint
tables at API startup.

**A `threads` table holds titles and last-used times.** The thread list reads one indexed table
instead of scanning every checkpoint. A row is created by the first message; its title changes
only when the user renames it. The messages stay in the checkpoints.

**Two connection pools.** A sync pool serves `PostgresExpenseRepository`, because the tools that
call it are sync. An async pool serves the checkpointer and the thread store. `core/database.py`
opens both and imports no feature module. Each store lives in its feature folder:
`expenses/postgres.py` and `conversations/store.py`.

**The graph is built at startup, inside the server's event loop.** `AsyncPostgresSaver` keeps the
loop it was created in, so `create_app` builds the stores and the graph in the FastAPI lifespan.
(It also seeded an empty `expenses` table until ADR-0007 gave each login its own copy.)

## Consequences

- **A restart loses nothing.** A delete waiting for approval resumes after the server restarts;
  `tests/integration/test_postgres_restart.py` checks this.
- **Two code paths for storage.** Each store contract has one test suite that runs on both
  implementations. The Postgres cases are marked `db` and run against `TEST_DATABASE_URL`, in CI
  too.
- **Column lists are kept by hand.** The insert uses the fields of `ExpenseDraft`, so a new field
  needs a migration and nothing else.
- **The terminal client stays on JSON and memory.** It runs the graph sync, and the Postgres
  checkpointer is async only.
- **Production Postgres is Neon's free plan, not Render's** (2026-12-21). Render's free
  database expires after 30 days and is deleted 14 days later. Supabase's free database pauses
  after a week without use and needs a manual restore. Neon's sleeps after 5 idle minutes and
  wakes on the next query in under a second. The compute is fixed at 0.25 CU, so the free 100
  CU-hours last about 400 running hours a month. The app connects with Neon's direct string and
  keeps its own connection pool. Nothing in the code depends on the host: only `DATABASE_URL`.
- **Seed ids were kept.** The shared seed loaded ids 1 to 371. Since ADR-0007, each login's copy
  gets new ids.
