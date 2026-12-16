# ADR-0005: Module layout

Status: Accepted · Date: 2026-12-16

## Context

The web API was one 221-line `api/app.py`, whose `create_app()` held every route as a nested
function, and the routes reached the graph, the run context and the conversation titles through
closure variables. The routes sat at the root (`/chat`), in the same URL space as the web client
that FastAPI serves at `/`.

The next milestones add to the backend. Postgres and a startup step that opens connections come
in M3.3. Login, logout, sandbox reset, a `current_user` check and usage limits come in M3.4. They
need FastAPI dependencies and a clear home for each feature. Postgres must also replace the JSON
store without changes outside the storage code.

The expense business logic lived inside the agent's tools: `add_expense` checked fields, saved
the expense and ran the policy rules. Only the LLM could reach that logic.

## Options

| Option | Layout | Problem |
|---|---|---|
| By layer | `api/`, `services/`, `models/`, `schemas/`, each holding every feature (the common FastAPI + LangGraph template) | A new feature spreads over four folders; `services/` grows into a catch-all |
| Full hexagonal | Domain, application, ports and adapters for everything, with LangGraph behind a port | LangGraph's interrupts, checkpoints and streaming are the product. Hiding them means rebuilding them, to guard against a swap that would need a rewrite anyway |
| **By feature module, with contracts only at the edges** | One folder per feature with its router, schemas, service and storage. A `Protocol` only where a swap is real | Tools reach business logic through one more call |

## Decision

Code is grouped by feature. A contract (a `Protocol`) sits only where an implementation can
really change.

```
src/expense_compliance/
  core/            settings, chat model factory, tracing
  expenses/        models, policy rules, ExpenseService, storage contract and JSON store
  employees/       model, lookup, GET /me
  conversations/   chat, resume and thread routes; request schemas; state helpers; events; SSE
  agents/          expense and policy agents; the expense tools
  orchestration/   supervisor and router
  retrieval/       policy search
  api/             app factory (main.py) and route dependencies (deps.py)
  wiring.py        picks the implementations, for the web API and the terminal client
  cli.py           terminal client
```

**The direction of calls.** Routes and tools call services. Services call storage through a
contract. Implementations meet the contract. Only `wiring.py` picks which implementation runs.

**The agent is an entry point, like the web API and the terminal.** It turns a sentence into a
call such as "add this expense". `ExpenseService` does the work: it saves the expense and runs
the policy rules. The tools keep the conversation side: they parse the model's arguments, ask the
follow-up questions the rules need (which meal, working late, a receipt for 25 or more), and
format the result for the model. The tool decides what to ask the user. The service decides what
is allowed.

**LangGraph is not wrapped.** The graph's interrupts, checkpoints and streaming run approvals,
saved conversations and streamed replies. They are the application's runtime, not a detail.

**Contracts where swaps are real.** Expense storage (`ExpenseRepository`: JSON now, Postgres in
M3.3), the chat model (`make_chat_model`: OpenAI or DeepSeek) and the checkpointer (in memory now,
Postgres in M3.3).

**Routes get what they need through `Depends`.** `create_app` puts the graph, the run context,
the titles and the model name on `app.state`. `api/deps.py` reads them, so tests can override
them and M3.4 can add `current_user` the same way.

**The API is versioned.** All routes live under `/api/v1`. `/health` stays at the root, where
hosting platforms look for it. The web client keeps the root for its own pages.

## Consequences

- **A new feature is one folder and one `include_router` line.** Users (M3.4) get `users/`
  with its own router, service and storage.
- **A new store is one class and one line in `wiring.py`.** Services, routes and agents don't
  change.
- **Business rules are tested without a model.** `tests/unit/test_expense_service.py` runs the
  service on its own. Tool tests check what the model sees.
- **One more call between a tool and the storage.** A tool now calls the service, which calls
  the store.
- **Clients must use `/api/v1`.** The old root paths no longer reach a route.
