# expense-compliance-assistant

**Tell it what you spent. It checks the expense policy for you and shows the rule it used.**

**Live demo:** https://expense-assistant-2rf0.onrender.com. Click **Try the demo**. The first
visit after a quiet spell takes about a minute while the free service wakes up.

![The web client saves a dinner in London and flags three policy sections](docs/images/web-client.png)

> [!WARNING]
> Plyvant is a fictional company. Its policy, its employees and their expenses are sample data.

## Quick start

You need Conda (or Python 3.12), Node 24, Docker and an OpenAI API key.

1. Install:

   ```bash
   git clone https://github.com/jairamshegde/expense-compliance-assistant.git
   cd expense-compliance-assistant
   conda env create -f environment.yml
   conda activate expense-compliance
   pip install -e .
   cp .env.example .env
   ```

2. In `.env`, fill in the variables marked **required** in [Configuration](#configuration).

3. Start Postgres, create the tables and the two login accounts, build the web client and start
   the server:

   ```bash
   docker compose up -d
   alembic upgrade head
   python scripts/seed_users.py
   (cd web && npm install && npm run build)
   uvicorn expense_compliance.api.main:create_app --factory --port 8000
   ```

4. Open http://localhost:8000 and log in as `demo` or `presenter` with the passwords from `.env`.
   Use Chrome or Firefox: the session cookie is Secure, and they treat `localhost` as secure.

## Configuration

Set these in `.env`. [.env.example](.env.example) has every variable with a comment.

**Web API**

| Variable | Default | What it sets |
| --- | --- | --- |
| `DATABASE_URL` | required | Postgres. Locally: `postgresql://expense:expense@localhost:5432/expense` |
| `JWT_SECRET` | required | Signs login tokens, at least 32 characters |
| `DEMO_PASSWORD`, `PRESENTER_PASSWORD` | required | The two login accounts, at least 12 characters. Rerun `scripts/seed_users.py` after a change |
| `MODEL_DEMO`, `MODEL_PRESENTER` | required | The chat model for each account type |
| `API_KEY_DEMO`, `API_KEY_PRESENTER` | required | The provider key for each account type. No fallback to `OPENAI_API_KEY` |
| `LLM_PROVIDER_DEMO`, `LLM_PROVIDER_PRESENTER` | `openai` | `openai` or `deepseek` |
| `FALLBACK_PROVIDER_PRESENTER`, `FALLBACK_MODEL_PRESENTER`, `FALLBACK_API_KEY_PRESENTER` | none | Optional. A second model the presenter can switch new conversations to. Set all three or none |
| `CURRENT_EMPLOYEE_ID` | `E1001` in `.env.example` | Required at startup. The web API takes the employee from the login |
| `TRUSTED_PROXY_HOPS` | `0` | Proxies in front of the API that append to `X-Forwarded-For`. `3` on Render: Cloudflare and the proxies behind it |
| `API_DOCS` | `true` | FastAPI's `/docs`, `/redoc` and `/openapi.json`. `false` in production |

**Terminal client and evals**

| Variable | Default | What it sets |
| --- | --- | --- |
| `LLM_PROVIDER` | `openai` | `openai` or `deepseek` |
| `MODEL` | required | A reasoning model |
| `REASONING_EFFORT` | `medium` | `low`, `medium` or `high` |
| `OPENAI_API_KEY`, `DEEPSEEK_API_KEY` | none | The key for the chosen provider. OpenAI also serves the embeddings |
| `EXPENSES_FILE` | `var/expenses.json` | Where the terminal client keeps expenses |

**Policy search, tracing and tests**

| Variable | Default | What it sets |
| --- | --- | --- |
| `POLICY_CONTEXT` | `stuffing` | `stuffing` (the whole policy in the prompt) or `retrieval` |
| `RETRIEVAL_METHOD` | `vector` | `vector`, `hybrid` or `bm25`, for `retrieval` only |
| `CHUNK_CONTEXT` | `llm` | `llm`, `heading` or `none` |
| `RERANK` | `true` | Re-rank the top 10 search results |
| `POLICY_MIN_RELEVANCE` | none | Below this re-rank score the answer is "not covered" |
| `EMBEDDING_MODEL` | `text-embedding-3-small` | OpenAI embedding model |
| `PHOENIX_COLLECTOR_ENDPOINT` | none (tracing off) | Locally: `http://localhost:6006/v1/traces` |
| `TEST_DATABASE_URL` | none (db tests skipped) | A separate database; the tests empty its tables |

**Web client** (`web/.env.local`, read at build time)

| Variable | Default | What it sets |
| --- | --- | --- |
| `VITE_DEMO_USERNAME`, `VITE_DEMO_PASSWORD` | none (button hidden) | The "Try the demo" button on the login screen |

## Usage

**Record an expense.** Type it in plain words:

> Add 75 for dinner in London last night

It saves the expense, checks it against the policy and lists any rule it breaks, with the section.
When a missing fact changes the result, such as a receipt, it asks first.

**Ask a policy question.**

> Is a client dinner of $180 for 3 people allowed?

The answer cites the policy sections it used. When the policy has no answer, it says "not
covered" instead of guessing.

**Delete an expense.**

> Delete my taxi expenses from last week

It shows the expenses and waits. You approve or reject in the chat.

| Account | Acts as | Limits |
| --- | --- | --- |
| `demo` | Priya Sharma | 7 messages per session, 3 logins per network per day |
| `presenter` | Daniel Okafor; can switch to Mei Lin | none per session |

Each login gets its own copy of the sample expenses. Settings, then "Reset sample data", restores
them. Both accounts have a daily token limit.

Also available:

| What | How |
| --- | --- |
| Chat in the terminal | `python -m expense_compliance.cli` |
| API reference | http://localhost:8000/docs and [docs/api.md](docs/api.md) |
| Web client with live reload | `npm run dev` in `web/`, then http://localhost:5173 |
| Traces of each conversation | http://localhost:6006, with `PHOENIX_COLLECTOR_ENDPOINT` set |

## Architecture

![Architecture: the web client calls the API on Render, which checks the session and limits, runs a supervisor with expense and policy agents, and keeps its data in Postgres](docs/images/architecture.svg)

- The **React web client** sends each message with a session cookie and shows the reply as it
  streams in, with citations and approval cards.
- The **FastAPI** service checks the session and the account's limits, then runs the agents and
  streams each step back as Server-Sent Events. Each login works on its own copy of the sample
  expenses, and each account type has its own model, API key and limits.
- A **supervisor** reads each message and picks the agents that handle it.
- The **expense agent** adds, lists, totals and deletes expenses through tools. Code applies the
  policy rules; the model only explains the result. A delete pauses the graph until you decide.
- The **policy agent** answers from the policy document. Code checks each cited section before you
  see the answer.
- **Postgres** keeps users, sandboxes, usage, expenses, conversations and checkpoints, so a
  pending approval survives a restart.

[docs/architecture.md](docs/architecture.md) follows one request from login to the streamed reply.

Code is grouped by feature ([ADR-0005](docs/adr/0005-module-layout.md)):

```
src/expense_compliance/
  core/            settings, database connections, chat model factory, tracing
  auth/            login, session tokens, the current user
  sandboxes/       each login's private copy of the sample data
  limits/          message cap, usage store, tier limits
  expenses/        expense model, policy rules, ExpenseService, storage
  employees/       employee lookup, GET /api/v1/me
  conversations/   chat, approval and thread routes, streamed events
  agents/          expense and policy agents and their tools
  orchestration/   supervisor that routes each message
  retrieval/       policy search
  api/             app factory and route dependencies
  wiring.py        picks the storage and models for the web API and the terminal
web/               React client
evals/             eval suites and datasets
```

Built with Python, LangGraph and LangChain; OpenAI or DeepSeek models; FastAPI and Pydantic;
Postgres 16, psycopg 3 and Alembic; React 19, TypeScript, Vite, Tailwind CSS and shadcn/ui;
Phoenix and OpenTelemetry for tracing.

## Tests and evals

```bash
pytest                              # offline, with fake models
TEST_DATABASE_URL=postgresql://expense:expense@localhost:5432/expense_test pytest
                                    # also the Postgres tests
cd web && npm test                  # web client
python -m evals.run <suite>         # real LLM calls, see evals/README.md
```

| What the eval checks | Result |
| --- | --- |
| The supervisor picks the right agents | 37 of 38 cases |
| Policy answers cite the right sections | 98% of 47 questions |
| The policy agent says "not covered" when it should | 15 of 15 questions |
| The policy rules flag the right seed expenses | 33 of 33 found, no false alarms |
| The agent fills the policy fields from plain words | 140 of 140 fields |

These cases also shaped the prompts and rules, so the scores are optimistic. Held-out cases come
in a later milestone.

## Deploy

The live demo runs on a free [Render](https://render.com) web service with a free
[Neon](https://neon.com) Postgres database, both in US East (N. Virginia). `render.yaml` describes
the service; the `Dockerfile` builds the web client and the API into one image.

1. **Neon:** create a project in AWS US East (N. Virginia). Set the compute to a fixed 0.25 CU,
   so the free monthly hours last. Copy the **direct** connection string, not the pooled one.
2. **Provider accounts:** give each tier's API key a hard spending cap. The code limits turns and
   daily tokens, but only the provider can stop a leaked key.
3. **Render:** New → Blueprint, then pick this repository. Render reads `render.yaml` and asks for
   the secret values: `DATABASE_URL` (the Neon string), a new `JWT_SECRET`, both passwords (the
   presenter's at least 24 random characters), both API keys, and `VITE_DEMO_PASSWORD`, which
   must equal `DEMO_PASSWORD`. Leave the three `FALLBACK_*` values empty, or set all three.
4. Each push to `main` deploys again. On start, the container applies migrations and creates or
   updates the two accounts (`scripts/start.sh`).

On the free plan the service sleeps after 15 idle minutes, and the next visit takes about a
minute to load. Conversations and pending approvals are kept in Postgres, so a restart loses
nothing.

## Contributing, license and links

- **Contributing:** branch off `main`, one change per pull request. Before you push, run the CI
  checks: `ruff check .`, `ruff format --check .`, `mypy src`, `pytest`, and in `web/`
  `npm run typecheck`, `npm run lint`, `npm test`. The pull request checklist asks whether this
  README needs an update.
- **License:** [MIT](LICENSE).
- **Docs:** [design doc](docs/design-doc.md), [architecture](docs/architecture.md),
  [architecture decisions](docs/adr),
  [API reference](docs/api.md), [evals](evals/README.md), [roadmap](docs/roadmap.md).
- **Issues:** [GitHub issues](https://github.com/jairamshegde/expense-compliance-assistant/issues).
