# expense-compliance-assistant

Conversational assistant for travel and expense (T&E) policy compliance:
a multi-agent LangGraph system with supervisor routing, human approval for
destructive actions, policy answers with checked citations, and evaluated routing and
retrieval.

> Status: in active development. The RAG eval (stuffing against retrieval) and a live demo are next.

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

### Tracing

```bash
docker compose up -d   # Phoenix at http://localhost:6006
# in .env: PHOENIX_COLLECTOR_ENDPOINT=http://localhost:6006/v1/traces
python -m expense_compliance.cli
```

Each conversation appears in Phoenix's `expense-compliance` project as one session, with the
router, agents, tools and LLM calls of every turn.
