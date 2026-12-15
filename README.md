# expense-compliance-assistant

**Tell it what you spent. It checks the expense policy for you and shows the rule it used.**

A chat assistant for travel and expense policy. Several LangGraph agents share the work. Code checks
every policy rule and every citation, and evals measure each part.

![The web client saves a dinner in London and flags three policy sections](docs/images/web-client.png)

*The user adds a dinner with wine. The agent asks for the receipt and saves the expense. The policy
check then flags three sections, and each chip opens the policy text.*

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

Halden & Co, its policy and its employees are fictional.

## How it works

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

- A **supervisor** reads each message and picks the agents that handle it.
- The **expense agent** adds, lists, totals and deletes expenses through tools. A delete pauses the
  graph until you decide.
- The **policy agent** answers from the policy document and returns the sections it used.
- A **FastAPI** service streams each run to the **React** web client as Server-Sent Events.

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

**Built with:** Python, LangGraph, FastAPI, React 19, TypeScript, Tailwind, shadcn/ui and
prompt-kit. Phoenix traces each run. pytest and Vitest test the code offline.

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
The Vite dev server reloads on save and forwards API calls to port 8000. `npm test` runs the
client's unit tests.

### Web API

```bash
uvicorn expense_compliance.api.app:create_app --factory --port 8000
curl -N -X POST localhost:8000/chat -H 'content-type: application/json' \
  -d '{"message": "Add 4 for coffee at lunch today"}'
```

`POST /chat` and `POST /resume` stream Server-Sent Events: `route`, `tool_call`, `tool_result`,
`token`, `citations`, `interrupt`, `error` and `done`. The `X-Thread-Id` response header names the
conversation. Send it back as `thread_id` to continue the conversation. To approve a delete, send
`POST /resume {"thread_id": ..., "decision": "approve"}`. `GET /threads/{thread_id}` returns the
conversation and any pending approval. `GET /threads` lists the conversations.

Every request acts for the `CURRENT_EMPLOYEE_ID` employee until sign-in arrives. The server keeps
conversations in memory, so a restart clears them.

### Tracing

```bash
docker compose up -d   # Phoenix at http://localhost:6006
# in .env: PHOENIX_COLLECTOR_ENDPOINT=http://localhost:6006/v1/traces
python -m expense_compliance.cli
```

Phoenix shows each conversation as one session in its `expense-compliance` project. Each turn
shows the router, the agents, the tools and the LLM calls.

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

The evals call paid APIs, and their scores vary between runs. Each run writes its results to
`evals/.out/`. The [ADRs](docs/adr) record the decisions the results support.
