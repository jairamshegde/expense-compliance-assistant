# expense-compliance-assistant

**Tell it what you spent. It checks the expense policy for you and shows the rule it used.**

A chat assistant for travel and expense policy. Several LangGraph agents share the work. Code checks
every policy rule and every citation, and evals measure each part.

> [!WARNING]
> Plyvant is a fictional company. Its policy, its employees and their expenses are sample data.

![The web client saves a dinner in London and flags three policy sections](docs/images/web-client.png)

## What it does

- **Records expenses from plain words.** "Add 75 for dinner in London last night" is enough.
- **Checks each new expense against the policy.** Code applies the rules. The model only explains
  the result.
- **Asks when a missing fact changes the result.** For example, it asks about a receipt or about
  working late.
- **Answers policy questions with citations.** Code checks each cited section before you see the
  answer.
- **Says "not covered" when the policy has no answer.** It doesn't guess.
- **Waits for your approval before it deletes anything.** You approve or reject in the chat.
- **Streams replies in the web client.** You can stop a reply, and you can switch on the agent's
  steps to see its tool calls.

## Why

Employees rarely know the expense policy when they spend. Finance finds the mistakes weeks later.
This assistant checks each expense the moment you record it, so you can fix it straight away.

## How it works

![Architecture: web client, web API, a supervisor with expense and policy agents, models and data](docs/images/architecture.svg)

- A **supervisor** reads each message and picks the agents that handle it.
- The **expense agent** adds, lists, totals and deletes expenses through tools. A delete pauses the
  graph until you decide.
- The **policy agent** answers from the policy document and returns the sections it used.
- A **FastAPI** service streams each run to the **React** web client as Server-Sent Events.

### Code layout

Code is grouped by feature. Each feature folder holds its own routes, service and storage
([ADR-0005](docs/adr/0005-module-layout.md)).

```
src/expense_compliance/
  core/            settings, database connections, chat model factory, tracing
  expenses/        expense model, policy rules, ExpenseService, storage
  employees/       employee lookup, GET /api/v1/me
  conversations/   chat, approval and thread routes, streamed events
  agents/          expense and policy agents; the expense tools call ExpenseService
  orchestration/   supervisor that routes each message
  retrieval/       policy search
  api/             app factory and route dependencies
  wiring.py        picks the storage and models for the web API and the terminal
```

The [architecture decision records](docs/adr) explain each choice and the evals behind it. The
[roadmap](docs/roadmap.md) shows what comes next.

## Results

| What the eval checks | Result |
| --- | --- |
| The supervisor picks the right agents | 37 of 38 cases |
| Policy answers cite the right sections | 98% of 47 questions |
| The policy agent says "not covered" when it should | 15 of 15 questions |
| The policy rules flag the right seed expenses | 33 of 33 found, no false alarms |
| The agent fills the policy fields from plain words | 140 of 140 fields |

These cases also shaped the prompts and rules, so the scores are optimistic. Held-out cases come
in a later milestone.

## Built with

| Part | Tools |
| --- | --- |
| Agents | Python, LangGraph, LangChain |
| Models | OpenAI or DeepSeek chat models, OpenAI embeddings |
| API | FastAPI with feature routers under `/api/v1`, Server-Sent Events, Pydantic |
| Storage | Postgres 16, psycopg 3, plain SQL, Alembic; a JSON file when no database is set |
| Web client | React 19, TypeScript, Vite, Tailwind CSS, shadcn/ui, prompt-kit |
| Tracing | Phoenix, OpenTelemetry |
| Tests | pytest, Vitest, ruff, mypy, GitHub Actions |

## Quick start

1. Create the Python environment and add your API keys to `.env`:

   ```bash
   conda env create -f environment.yml
   conda activate expense-compliance
   cp .env.example .env
   ```

2. Build the web client:

   ```bash
   cd web && npm install && npm run build && cd ..
   ```

3. Start Postgres, create the tables and the two login accounts. In `.env`, set
   `DATABASE_URL=postgresql://expense:expense@localhost:5432/expense`, `JWT_SECRET`,
   `DEMO_PASSWORD` and `PRESENTER_PASSWORD` (see `.env.example`). Set each tier's model and key
   too: `MODEL_DEMO`, `API_KEY_DEMO`, `MODEL_PRESENTER` and `API_KEY_PRESENTER`. Create one
   OpenAI project per tier, a key in each, and a monthly hard limit (for example $3) on the demo
   project. Then:

   ```bash
   docker compose up -d
   alembic upgrade head
   python scripts/seed_users.py
   ```

   The web server needs Postgres. The terminal client does not: it keeps expenses in
   `var/expenses.json`.

4. Start the server:

   ```bash
   uvicorn expense_compliance.api.main:create_app --factory --port 8000
   ```

5. Open http://localhost:8000 and log in as `demo` or `presenter`. The session cookie is
   Secure, so use a browser that treats `localhost` as secure (Chrome, Firefox). To show a
   "Try the demo" button, copy `web/.env.example` to `web/.env.local`, fill it in and rebuild.

| Also available | How |
| --- | --- |
| Chat in the terminal | `python -m expense_compliance.cli` |
| API docs | http://localhost:8000/docs and [docs/api.md](docs/api.md) |
| Web client with live reload | `npm run dev` in `web/`, then http://localhost:5173 |

## Tests and evals

```bash
pytest                              # offline, with fake models
TEST_DATABASE_URL=postgresql://expense:expense@localhost:5432/expense_test pytest
                                    # also the Postgres tests (marked db)
cd web && npm test                  # web client unit tests
python -m evals.run <suite>         # real LLM calls, see evals/README.md
```

## Tracing

```bash
docker compose up -d   # Postgres, and Phoenix at http://localhost:6006
# in .env: PHOENIX_COLLECTOR_ENDPOINT=http://localhost:6006/v1/traces
```

Phoenix shows each conversation as one session. Each turn shows the router, the agents, the tools
and the LLM calls.
