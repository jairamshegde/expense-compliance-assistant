# expense-compliance-assistant

Conversational assistant for travel and expense (T&E) policy compliance:
a multi-agent LangGraph system with supervisor routing, human approval for
destructive actions, policy answers with checked citations, and evaluated routing,
retrieval and answers.

> Status: in active development. Policy checks on every new expense and a live demo are next.

## Why

Employees don't know the expense policy at the moment they spend. Violations
are found late, by finance. This assistant records expenses in conversation
and is designed to check each one against policy when it is recorded.

Halden & Co, its policy and its employees are fictional.

## Architecture

```mermaid
flowchart TD
    START([User message]) --> supervisor{Supervisor<br/>plans which agents}
    supervisor -->|plan| dispatch[Dispatch]
    supervisor -->|greeting or out of scope| END([Reply])
    dispatch --> expense[Expense agent<br/>tools + approval for deletes]
    expense --> dispatch
    dispatch --> policy[Policy agent<br/>context, answer, checked citations]
    policy --> dispatch
    dispatch -->|plan finished| END
```

## Key decisions

See [docs/adr](docs/adr).

## Run locally

```bash
conda env create -f environment.yml
conda activate expense-compliance
cp .env.example .env   # add your keys
python -m expense_compliance.cli
```

### Web client

```bash
cd web && npm install && npm run build && cd ..
uvicorn expense_compliance.api.app:create_app --factory --port 8000   # open http://localhost:8000
```

For development, run uvicorn as above and `npm run dev` in `web/`, then open http://localhost:5173.
The Vite dev server reloads on save and forwards API calls to port 8000. `npm test` runs the client's
unit tests.

### Web API

```bash
uvicorn expense_compliance.api.app:create_app --factory --port 8000
curl -N -X POST localhost:8000/chat -H 'content-type: application/json' \
  -d '{"message": "Add 4 for coffee at lunch today"}'
```

`POST /chat` and `POST /resume` stream Server-Sent Events: `route`, `tool_call`, `tool_result`,
`token`, `citations`, `interrupt`, `error` and `done`. The `X-Thread-Id` response header names the
conversation; send it back as `thread_id` to continue, or to approve a delete with
`POST /resume {"thread_id": ..., "decision": "approve"}`. `GET /threads/{thread_id}` returns the
conversation and any pending approval. Until authentication is added, every request acts for the
`CURRENT_EMPLOYEE_ID` employee, and conversations are lost on restart.

### Tracing

```bash
docker compose up -d   # Phoenix at http://localhost:6006
# in .env: PHOENIX_COLLECTOR_ENDPOINT=http://localhost:6006/v1/traces
python -m expense_compliance.cli
```

Each conversation appears in Phoenix's `expense-compliance` project as one session, with the
router, agents, tools and LLM calls of every turn.

### Tests and evals

```bash
pytest                          # offline, with fake models
python -m evals.run routing     # supervisor routing, real LLM
python -m evals.run retrieval   # policy search configurations
python -m evals.run rag         # policy answers: whole policy against retrieval
python -m evals.run judge       # answer judge against hand labels
python -m evals.run policy_checks            # policy rules on the seed expenses, no LLM calls
python -m evals.run policy_checks --fields   # plus the fields the agent fills, real LLM
```

Evals call paid APIs and vary between runs. Results are written to `evals/.out/`; the decisions
they support are in [docs/adr](docs/adr).
