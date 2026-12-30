# Roadmap

Milestones, work packages (WPs) and acceptance criteria. Each WP is one branch and one pull
request. A milestone is tagged when all its WPs are merged.

| Milestone | Outcome | Tag | Status |
|---|---|---|---|
| M0 Foundation | Expense agent, supervisor, routing eval and supervisor design comparison, with CI | v0.1 | Done |
| M1 Policy answers | Policy questions answered from the policy document, with citations | v0.2 | Done |
| M2 Policy check on add | Every new expense checked against policy, in code | v0.3 | Done |
| M3 Service | Async API, Postgres, JWT auth with tiers, web client, deployed | v0.4 | Done |
| M4 Observability | Tracing (Phoenix locally, Arize AX deployed), failure handling, approval audit trail | v0.5 | Done |
| M5 Evaluation | Held-out datasets, graders, LLM judge, eval gate in CI, live scoring | v0.6 | In progress |
| M6 Agentic retrieval | Policy agent re-queries when context is insufficient, adopted only if evals justify it | v0.7 | On hold |
| M7 Agent context | Each agent receives only the context it needs | v0.8 | Planned |
| M8 Insights agent | Read-only spending analysis, built eval-first, with parallel analysis | v0.9 | Planned |
| M9 Guardrails | Injection resistance, PII redaction, escalation, run caps; must-never suite blocks releases | v0.10 | Planned |
| M10 Report agent | Monthly summary with verified figures, writer–reviewer loop, release gate | v0.11 | Planned |
| M11 Performance and claim resolution | Measured latency and cost, optimisations, flagged-claim resolution | v1.0 | Planned |

## Current state

M0 to M4 are complete. The API (M3.1) and the web client (M3.2) are done, the code is grouped by
feature module under a versioned `/api/v1` (ADR-0005), and expenses and conversations are kept in
Postgres (M3.3, ADR-0006). M3.4 added login with a session cookie, per-login sandboxes, thread
owners, reset, the presenter's employee switch and fallback model, and each tier on its own model,
key and limits (ADR-0007). M3.5 deployed the service to Render with Postgres on Neon:
https://expense-assistant-2rf0.onrender.com. M4.1 sends the deployed service's traces to Arize AX
(ADR-0008), and M4.2 gives each failure a clear message and never hides a saved expense. M4.3 records
every delete decision, shows them on the Decision history page, and logs JSON with a request id. M5.1
splits the eval cases into dev and holdout and adds the end-to-end suite (ADR-0009). M5.2 gives
each suite its own pass marks on both splits, with repeats, cost and time. M5.3 is next.

## Target architecture

The system at v1.0. Labels show the milestone that builds each part.

```mermaid
flowchart TD
    web["Web client (M3)"] -->|SSE| api["FastAPI (M3)<br/>JWT auth · tier limits · thread ownership · run caps (M9)"]
    api --> sup{"Supervisor: router (M0)<br/>plans which agents"}

    sup --> expense["Expense agent (M0)<br/>add · list · total · delete<br/>approval before deletes"]
    sup --> policy["Policy agent (M1, M6)<br/>whole policy in context · citations<br/>not covered · escalation (M9)"]
    sup --> insights["Insights agent (M8)<br/>read-only analysis<br/>parallel per category"]
    sup --> report["Report agent (M10)<br/>parallel sections<br/>writer–reviewer loop"]
    sup --> claim["Claim resolution (M11)<br/>full supervisor subgraph"]

    expense --> check["Policy check on add (M2)<br/>rules in code, LLM explains"]
    check --> policy
    claim --> policy
    claim --> expense
    report --> insights

    expense --> db
    insights --> db
    report --> db
    api --> db
    policy --> idx["Policy index (M1)<br/>BM25 + embeddings"]

    db[("Postgres (M3)<br/>expenses · users · sandboxes · threads<br/>usage · approvals · reports · checkpoints")]

    api -.-> phoenix["Phoenix locally, Arize AX deployed (M4)<br/>traces · experiments"]
    ci["CI (M0, M5, M10)<br/>tests · eval gate · must-never suite"] -.-> api
```

Rules that hold across the diagram:

- Only the supervisor graph has a checkpointer. Every agent is a subgraph that uses it.
- Approval for deletes lives inside the expense agent, so every path to a delete passes through
  it, including the claim-resolution path.
- The policy check after an add is a fixed step inside the expense agent. It runs whichever route
  led to the add.
- Insights and report agents only read expenses. Only the expense agent changes them.

## Definition of done (every WP)

- `pytest` passes offline. `ruff` and `mypy` are clean.
- New behaviour has tests. Eval scores are reported in the PR when prompts, agents or retrieval
  changed.
- Decisions are recorded in the design doc's decision log, and in an ADR when they have
  trade-offs.
- The docs match the code: file paths, names, and this roadmap's status table and current state.
- The PR description has Summary, Changes, How to test, Results, Follow-ups.
- No secrets in the diff. The words from the writing rule in `CLAUDE.md` don't appear.

---

## M0 Foundation (v0.1)

**Goal:** the expense agent, the supervisor and the routing eval in `src/expense_compliance/`,
with tests and CI.

### M0.1 Domain, data and expense tools

- `config.py`: settings from the environment (`OPENAI_API_KEY`, `MODEL`, `CURRENT_EMPLOYEE_ID`).
  `CURRENT_EMPLOYEE_ID` is required, with no default in code; `.env.example` sets the seed
  employee. M3 removes it: identity then comes only from the JWT.
- `models.py`: the `Expense` schema and the `Category` literal. Field rules are in
  `docs/design-doc.md`, section 6.
- `expenses/repository.py`: an `ExpenseRepository` protocol with a JSON-file implementation. M3 replaces
  the implementation without changing the interface.
- `agents/expense/tools.py`, with structured results:
  - `add_expense`
  - `list_expenses`
  - `total_expenses`: totals per category plus an overall total
  - `delete_expenses(expense_ids)`: several expenses in one call, so one approval covers them
- Sample data and eval sets:

| File | Contents |
|---|---|
| `data/policy/expense_policy.md` | The expense policy, with version history |
| `data/seed/employees.json` | Employees, home cities, titles |
| `data/seed/team_expenses.json` | Expenses for the whole team |
| `data/seed/expenses_e1001.json` | Seed expenses for the default employee |
| `evals/datasets/policy_checks.json` | Expected verdict and reasons per expense |
| `evals/datasets/routing.jsonl` | Single-turn routing cases |
| `evals/datasets/routing_multiturn.jsonl` | Routing cases with conversation history |
| `evals/datasets/rag.jsonl` | Policy questions with expected sections |
| `evals/datasets/e2e.jsonl` | End-to-end scenarios |

- `data/README.md`: what each file contains, the default employee (E1001), and the record fields.
- The policy-check answer key is independent of the code it grades: `expenses/rules.py` (M2) is
  written from the policy document only.

**Acceptance criteria**

- Unit tests cover:
  - an amount of 25 or more without `has_receipt` is rejected, and an amount under 25 is accepted
  - `id`, `employee_id` and `submitted_on` are set by code
  - another employee's expenses can't be listed, totalled or deleted
  - totals are correct
- Every file names the company Plyvant.

### M0.2 Expense agent

- `agents/expense/`: state, prompts, graph. `build_expense_graph()` returns the graph compiled
  without a checkpointer.
- The tool node pauses with `interrupt()` before deletes only, and the pause carries the expenses
  to be deleted. A rejection returns `ToolMessage`s that tell the LLM not to retry.
- The resume value is an `ApprovalDecision`: `{"decision": "approve" | "reject", "reason"?}`. The
  rejection `ToolMessage` carries the user's reason. A value that doesn't parse is a reject.
- The caller passes the runtime context (employee, repository) on every run, including resumes.

**Acceptance criteria.** Integration tests with a fake chat model and an in-memory checkpointer:

- An add saves the expense.
- A delete pauses, and the `__interrupt__` lists the expenses.
- Resuming with approve deletes them. Resuming with reject keeps them, and every tool call gets a
  `ToolMessage`.
- A side effect placed after the interrupt runs exactly once across the pause and the resume.
- Mounted as a node in a parent graph that owns the checkpointer: the pause surfaces at the
  parent, resuming the parent completes the delete, and the user's message appears once.
- A reject passes its reason to the LLM. An unclear resume value keeps the expenses.
- An identity sent by the model is replaced by the session's. A bad tool call returns an error
  `ToolMessage` and the run continues.

### M0.3 Orchestration and CLI

- `orchestration/router.py`: `Route`, the routing rules, `conversation_view`, `decide`.
- `orchestration/supervisor.py`: the supervisor and `dispatch` nodes. Agents that aren't built yet
  get fixed "not available yet" replies. `build_app(checkpointer)` compiles it.
- `llm.py`: the chat model factory for OpenAI and DeepSeek, with reasoning replayed from our own
  history (ADR-0002).
- `cli.py`: the streaming terminal client. It shows route, tool-call and tool-result lines, and
  prompts for approval, and for an optional reason after a reject. On first run it seeds
  `var/expenses.json` from the team expenses.

**Acceptance criteria.** Tests cover:

- `dispatch` order
- "not available" replies don't change `last_agent`
- the router fallback on an exception
- the `conversation_view` format
- an approval resumes the paused agent without calling the router

### M0.4 Routing eval and CI

- `evals/run.py`: `python -m evals.run routing` prints a pass/fail line per case and the score. It
  exits non-zero below the 95% target, and writes a JSON summary to `evals/.out/`, which is
  gitignored.
- `.github/workflows/ci.yml`: ruff, mypy and pytest on every push and PR. No secrets, no LLM calls.

**Acceptance criteria**

- CI is green on the PR.
- The routing eval scores at least 95%, and the score is reported in the PR.

### M0.5 Supervisor design comparison

- `experiments/subagents_as_tools/`: a second supervisor in which an LLM calls the expense agent
  as a tool, reads the result and writes the reply. It reuses the package's expense agent and
  routing rules unchanged.
- A path eval on the same routing cases: the first supervisor call, and the full path with a step
  limit.
- Measured on both designs: LLM calls for a simple add, routing score, follow-up handling, and
  whether the specialist's wording reaches the user.

**Acceptance criteria**

- `python -m experiments.subagents_as_tools.eval` runs both designs and prints the comparison.
- ADR-0001's evidence table is updated with the numbers measured here.
- Nothing in `src/` imports from `experiments/`.

---

## M1 Policy answers (v0.2)

**Goal:** the policy agent answers questions from the policy document, cites the sections it
used, and says "not covered" when the policy is silent. Retrieval is measured against a
whole-policy-in-the-prompt baseline before it is adopted.

### M1.1 Ingestion and chunking

- Parse the policy document into chunks with metadata: `section_id` (for example `3.4`), title
  and policy version. Tables are never split.
- Build two strategies: section-based, and fixed-size with overlap. Sizes are counted in tokens
  with `tiktoken`'s `cl100k_base`, the embedding model's tokenizer. A fixed-size chunk is cut
  only between blocks, so its size is a maximum, and it records every section id it covers.
- The parser also returns a lookup from `section_id` to title, text and version. Citations are
  shown from it (M1.4).

**Acceptance criteria**

- Unit tests: every section is present exactly once in the section-based chunks, tables are
  whole, and fixed-size chunks stay within the token limit and overlap as configured.
- The PR reports the chunk count and the token sizes (min, median, max) for each strategy.
- First, check that `evals/datasets/rag.jsonl` labels the expected section ids. If it doesn't,
  stop and report before going further.

### M1.2 Local tracing

- Phoenix in `docker compose`. Tracing through `openinference-instrumentation-langchain` and
  `arize-phoenix-otel`, project name `expense-compliance`.
- Tracing is on only when the Phoenix endpoint is set. Tests and CI run with it off and need no
  network.
- Later WPs add their own spans; retrieval adds a `retrieve` span (M1.3).

**Acceptance criteria**

- A CLI turn appears in local Phoenix with the router, the agent, the tools and the LLM calls.
- `pytest` passes with tracing off.

### M1.3 Hybrid retrieval

- Keyword search (BM25) plus OpenAI embeddings, merged with reciprocal rank fusion. The top 10
  can be re-ranked with relevance probabilities from OpenAI's Decisions API.
- Chunks can carry search-only context: the section heading path, or a context an LLM writes
  per chunk with the whole document (contextual retrieval).
- Follow-up questions are rewritten into a standalone query from the conversation before
  retrieval.
- Build the index at startup. Cache embeddings on disk, keyed by a hash of the content.
- A `retrieve` span records the query, the rewritten query, and the chunk ids and scores.
- New eval suite `retrieval`: Precision@K, Recall@K and MRR against the expected sections, on
  `rag.jsonl` and `rag_multiturn.jsonl`.

**Acceptance criteria**

- The PR includes a results table comparing:
  - BM25 only
  - vector only
  - hybrid
  - hybrid with re-ranking
  - both chunking strategies
- Each configuration also reports query latency, and the embedding tokens and cost to build
  the index.
- Scores are broken down by question type, and the PR lists the cases that only BM25 or only
  vector search finds, so the table shows where hybrid helps.
- Multi-turn cases are scored on the raw follow-up, the rewritten query and the labelled
  `standalone_question`, which shows what query rewriting adds.
- *Decision needed:* choose the configuration from the table, and record it in ADR-0003
  (retrieval design). Decided: section chunks with LLM context, vector search, Decisions
  re-ranking; each choice is a setting.

### M1.4 Policy agent

- A workflow, not an agent: select context, then answer. The answer is structured output:
  `{answer, citations: [section_id], covered: bool}`.
- Context selection is one swappable step:
  - `stuffing`: every section of the current policy, built first as the baseline. The policy
    goes first in the system prompt so its prefix can be served from the prompt cache.
  - `retrieval`: the M1.3 configuration, with query rewriting for follow-ups.
  - `POLICY_CONTEXT` picks one; `stuffing` is the default until M1.5 decides.
- The question is the latest user message, even when another agent replied after it in the
  same turn ("add 30 for lunch, and is wine allowed?").
- `rag.jsonl` has 12 labelled not-covered questions. On them the re-rank relevance probability
  leaves a gap from 0.24 to 0.67 (ADR-0003). `POLICY_MIN_RELEVANCE` stays unset until M1.5
  chooses the context strategy. The threshold supports the model's `covered` judgement and
  doesn't replace it.
- Code checks that every citation is one of the sections in the context. A section id covers
  its subsections: `12` covers `12.1`. If a citation fails, or retrieval confidence is below the
  threshold, the reply is "not covered by the policy". A citation must also name a section that
  exists. Rejected ids are recorded on the `policy_answer` span, so they show in Phoenix.
- Code fills each citation's title and text from the section lookup. The model supplies only
  section ids, and the user is shown whole sections, never fixed-size chunks.
- Answers use the current policy version only.
- Add `policy_agent` to the built agents in the supervisor. The CLI prints the cited sections
  under the answer.
- Questions about an expense already recorded ("is the 72 dinner I added okay?") are answered
  from what the user says. Looking the expense up comes with the policy check in M2.

**Acceptance criteria**

- Unit tests for citation validation (including parent ids), citation text from the document,
  and the low-confidence path.
- The routing eval still scores at least 95%.

### M1.5 RAG eval

- New suite `rag` on `rag.jsonl` and `rag_multiturn.jsonl`, run once per context strategy:
  - Correctness, graded by code where possible: the cited section matches the expected one.
  - Not-covered behaviour.
  - Version traps: questions about superseded limits get the current answer.
  - Follow-ups: `rag_multiturn.jsonl` runs through both strategies, so later turns are checked
    against their citations rather than assumed to stay grounded as the conversation grows.
  - Input tokens, cached tokens, cost and latency per turn.

**Acceptance criteria**

- Not-covered rows: 100%.
- Cited-section accuracy: at least 90%.
- The PR has a comparison table of `stuffing` against `retrieval`.
- *Decision needed:* which strategy the policy agent uses, and at what corpus size the answer
  changes. Record it in ADR-0003.
- *Decision needed, if retrieval wins:* the `POLICY_MIN_RELEVANCE` value, read from full answers
  on the not-covered and answerable rows.

Decided (ADR-0003): stuffing. Citations 0.98 against 0.85, not covered 1.00 for both, 1.5 s
against 2.1 s median latency, $0.09 against $0.39 per 1k turns. Retrieval missed the city tier
table that most city questions depend on. Before M1 closes:

- Done: answer and rewrite steps see the last 10 turns, not 3; the RAG eval had found answers
  that lost a city named 5 turns earlier.
- Done: the judge gets the cited and expected section text and, for follow-ups, the standalone
  question. The judge check gained correct answers with true extra detail and an invented
  limit; agreement 20 of 21.

---

## M2 Policy check on every add (v0.3)

**Goal:** every saved expense is checked against the policy. Code makes the comparison; the LLM
explains the result and cites the section.

### M2.1 Policy facts and rules in code

- New expense fields that the agent fills from the user's words: `meal`, `has_alcohol`,
  `working_late`, `approved_by`, `item_type`. `add_expense` asks for `meal` on meals expenses.
  Seed expenses get the new fields once, checked by hand. See ADR-0004.
- `expenses/rules.py`: one function per rule, for every rule in ADR-0004, including the ones that
  read earlier expenses (daily meal cap, monthly office supplies, duplicates). Each finding returns
  its section id, its verdict (`violation` or `needs_approval`) and the computed numbers.

**Acceptance criteria**

- A unit test per rule, including boundary values.
- A test that every section a rule cites exists in the policy document.

### M2.2 Fixed check step

- `add_expense` runs the rules after every successful save, so the check happens whichever route
  led to the add. The result carries the findings and the text of each cited section. The agent
  explains them together with the add confirmation.

**Acceptance criteria**

- Integration test: an add over a limit returns a warning that cites the right section.
- The check runs even when the add came through a two-agent request.

### M2.3 Policy-check eval

- New suite `policy_checks` with two parts. Rules: code verdicts on the 371 seed expenses, scored
  against `evals/datasets/policy_checks.json`. Fields and explanation: the agent's fields and reply
  on new cases with varied wording, in `evals/datasets/policy_fields.jsonl`.
- `add_expense` asks whether the user worked late before it saves a dinner in the home city.
  There is no update tool, so the answer can't be added later.

**Acceptance criteria**

- Rules: recall of at least 98% and precision of at least 90%, both computed from the code
  results.
- Fields: at least 95% of the new fields filled correctly.
- Explanations cite the expected section.

---

## M3 Service (v0.4)

**Goal:** a deployed web application with durable state, authentication, per-tier limits, and
streaming replies.

### M3.1 API and streaming

- FastAPI app factory. Endpoints:
  - `POST /api/v1/chat` `{thread_id?, message}` and `POST /api/v1/resume` `{thread_id, decision, reason?}`, both
    returning Server-Sent Events
  - `GET /health`
- The graph runs with `astream(stream_mode=["updates", "messages"], subgraphs=True)`. The runtime
  context carries `employee_id`, `tier` and `sid`.
- Until M3.3, the API used the JSON expense store and an in-memory checkpointer. Until M3.4, it
  acts for one fixed user from config.

| Event | Payload |
|---|---|
| `route` | agents chosen |
| `tool_call` | tool call id, name, args |
| `tool_result` | tool call id, content |
| `token` | text, from agent nodes only |
| `citations` | section id, title and text for each cited section |
| `interrupt` | expenses awaiting approval |
| `limit` | which limit was reached |
| `error` | user-safe message |
| `done` | none |

**Acceptance criteria**

- Tests with a fake chat model check the event order for an add, and for a delete followed by
  approve.

### M3.2 Web client

- `web/`: React, TypeScript and Vite, with prompt-kit chat components. `vite build` writes static
  files that FastAPI serves, so there is still one service and one origin.
- Chat with streaming tokens and a stop button; a "show agent steps" toggle for route and tool
  lines.
- Approve and reject buttons on `interrupt`, with an optional reason for a reject.
- Citation chips under a policy answer, for example "§3.1 Meal limits". Hover shows a short
  preview; a click opens the full section text, tables included.
- New conversation.
- Reads the SSE stream with `fetch` and `ReadableStream`.

**Acceptance criteria**

- A manual test script in the PR covers: add, delete with approve, delete with reject, stop
  during a reply, a page reload during a pending approval, and opening a citation.

### M3.3 Persistence

- `docker-compose.yml`: Postgres 16 and Phoenix, for local development.
- Migrations create the tables the code uses now. The others arrive with their code: `users`,
  `sandboxes` and `usage` in M3.4, `approvals` in M4.3.
  - `expenses`
  - `threads` (thread_id, title, created_at, updated_at)
- A Postgres `ExpenseRepository`, a thread store, and `AsyncPostgresSaver` as the checkpointer.
- Postgres is used when `DATABASE_URL` is set. Without it, the JSON store and memory stay, for the
  terminal client, the evals and the offline tests.

**Acceptance criteria**

- Database integration tests, marked `db`, pass against compose Postgres.
- A paused delete resumes correctly after the process restarts.

### M3.4 Authentication and tiers

Four pull requests: login, sandboxes, tiers and limits, then the presenter's fallback provider.
See ADR-0007.

- The web API requires Postgres. The terminal client and the evals keep the JSON store.
- Migrations add:
  - `users` (username, password_hash, tier, employee_id, token_version)
  - `sandboxes` (sid, user_id, ip_hash, created_at), and `sandbox_id` on `expenses`
  - `sid` and `employee_id` on `threads`
  - `usage` (sid, user_id, day, requests, input_tokens, output_tokens)
- `scripts/seed_users.py` creates the `demo` and `presenter` accounts from the `DEMO_PASSWORD`
  and `PRESENTER_PASSWORD` environment variables. A changed password ends that account's
  sessions.
- `POST /api/v1/auth/login`, limited to 10 failed attempts per IP address in 15 minutes, and
  `POST /api/v1/auth/logout`, which clears the cookie only.
- The JWT uses HS256 with the claims `sub`, `tier`, `employee_id`, `sid`, `ver`, `iat`, `exp`. It
  is stored in an HttpOnly, Secure, SameSite=Lax cookie.
- A `current_user` dependency verifies the signature, the expiry, and that `ver` matches the
  user's `token_version`.
- Each demo login gets a sandbox: a private copy of the seed expenses. A presenter login reopens
  its latest sandbox. `POST /api/v1/reset` empties and refills it with the same `sid`; the turn
  count and usage stay, so a reset gives no extra turns.
- Thread ownership is checked on `/api/v1/chat`, `/api/v1/resume` and every `/threads` route.
- Limits are checked before each turn. Usage is recorded from `usage_metadata` after each turn.
- Every user message is capped at 200 tokens, for both tiers, before any LLM call.
- Each tier has its own API key (`API_KEY_DEMO`, `API_KEY_PRESENTER`), with no fallback to
  another key. The owner sets a hard spending limit on the demo key's OpenAI project.
- The presenter tier can switch between two seed employees, to demonstrate data isolation, and
  can switch new conversations to a fallback provider when one is configured.
- Web client: a login screen with a short intro and a "Try the demo" button, logout, reset
  sandbox, limit messages and turns left.

Tier values, set in config and adjustable:

| Setting | demo | presenter |
|---|---|---|
| Provider and model | `LLM_PROVIDER_DEMO`, `MODEL_DEMO` | `LLM_PROVIDER_PRESENTER`, `MODEL_PRESENTER` |
| API key | `API_KEY_DEMO` | `API_KEY_PRESENTER` |
| Reasoning effort | low | high |
| Max output tokens per reply | 800 | 4,000 |
| User message | 200 tokens | 200 tokens |
| Turns per session | 7 | no limit |
| Logins per IP address per day | 3 | no limit |
| Tokens per day, whole account | 500,000 | 2,000,000 |
| Graph step limit | 15 | 40 |
| Token lifetime | 1 hour | 8 hours |

**Acceptance criteria.** Tests cover:

- expired token rejected
- stale `ver` rejected
- `employee_id` in the request body ignored
- another session's `thread_id` returns 404
- each limit enforced
- the login rate limit

A manual test script in the PR covers login, reset sandbox and a limit reached in the web client.

### M3.5 Deployment

- `Dockerfile`: a Node stage builds `web/`; the slim Python image (pip) copies in the static files.
- `render.yaml`: the web service, environment variables, a health check, and migrations on
  start. Postgres runs on Neon (ADR-0006).
- The README gets the live URL and run instructions.
- `docs/architecture.md`: the system diagram and the path of one request, from login through
  JWT check, `/api/v1/chat`, supervisor, agent, tool, approval and Postgres, back to the streamed reply.

**Acceptance criteria**

- The live URL works for both tiers.
- A pending approval completes after a service restart.

---

## M4 Observability and resilience (v0.5)

### M4.1 Tracing

- Builds on local tracing (M1.2) for the deployed service.
- Span attributes: account, tier, sid, thread_id. No credentials.
- The deployed service sends traces to Arize AX Free; local work stays on Phoenix (ADR-0008).

**Acceptance criteria**

- Any reply in the web client can be found in Arize AX by `thread_id`, showing the router, the
  agent, the tools and the LLM calls.

### M4.2 Failure handling

- LLM calls get timeouts, plus up to 2 retries with backoff for transient errors.
- Provider unavailable: an `error` event. An expense saved before the failure is kept, and the
  message and the conversation say so.
- Tool exceptions become structured error `ToolMessage`s.
- Hitting the graph step limit gives a clear message.
- A client disconnect stops the run safely.

**Acceptance criteria**

- A test per failure mode, using fakes that raise.

### M4.3 Audit trail

- A migration adds `approvals` (thread_id, tool_call_id, sid, employee_id, decision, reason,
  expense_ids, a copy of the expenses, decided_at).
- Each approval decision and its reason is written to `approvals` after the interrupt,
  idempotent by `thread_id` and `tool_call_id`.
- `GET /api/v1/approvals` and the **Decision history** page in the web client list the decisions of
  the session's employee.
- Structured JSON logs carry a request id.

**Acceptance criteria**

- Approve, reject, and a resume after restart each produce exactly one audit row.

---

## M5 Evaluation and CI gate (v0.6)

### M5.1 Datasets

- Add a `split` field (`dev` or `holdout`) to every dataset except `policy_checks.json`, which tests
  rules in code, with no prompt to tune.
- Add at least 15 new held-out routing cases, written independently of past failures.
- Add the `e2e` suite from `evals/datasets/e2e.jsonl`. Three cases wait for later milestones:
  e2e-05 (M8), e2e-06 (M10) and e2e-07 (M9.5).
- DeepEval runs the cases; code applies the gate to each split (ADR-0009).

First scores (`gpt-6-luna`, one run): routing dev 38/38, holdout 14/15; e2e dev 7/7, holdout 4/5.
Both holdout failures were the router declining a request it should pass on (route-29, e2e-13).
After a fix to its rules, those two cases moved to dev and two new ones replaced them: routing dev
39/39, holdout 15/15; e2e dev 8/8, holdout 5/5.

### M5.2 Graders

- `routing`, `rag`, `policy_checks --fields` and `e2e` share one runner. Each suite has its own pass
  marks, applied to dev and to holdout.
- Code graders for:
  - routing
  - tool calls by name; their arguments are checked through the saved expense
  - outcomes (saved fields against expected values)
  - trajectory (agents in order, tools called, and at most 6 LLM calls per message, with the real
    tools on temporary data)
- `rag` gates the whole-policy prompt, which the app uses. Other strategies run on request.
- `--repeat N` counts every run, lists the unstable cases, and reports pass^N.
- Cost and latency per case, from usage metadata.

First scores (`gpt-6-luna`, three runs per case, 906 LLM calls, about $0.07):

| Suite | Pass mark | Dev | Holdout |
| --- | --- | --- | --- |
| `routing` | 95% of cases | 116/117 | 45/45 |
| `rag`, citations | 90% | 137/141 | 24/24 |
| `rag`, not covered | 100% | 45/45 | 12/12 |
| `policy_checks --fields` | 95% of details | 420/420 | 120/120 |
| `e2e` | 95% of cases | 24/24 | 15/15 |

Four dev cases are unstable. In mt-06 the router once declined a "nah" that belongs to the expense
agent. In rmt-03, rmt-05 and rmt-10 the policy agent sometimes answers a follow-up question with "not
covered". No message in `e2e` used more than 4 LLM calls.

### M5.3 LLM judge for RAG faithfulness

- Builds on the M1.5 judge (`evals/judge.py`): one Decisions API predicate per answer, given
  the relevant policy sections, 20 of 21 agreement with hand labels. Extend the labels to the
  holdout split and address its known limits (omitted conditions, answers that list every tier).
- Report the agreement rate.

### M5.4 Eval gate

- `.github/workflows/evals.yml`: runs when started by hand, or when a PR has the `run-evals`
  label. It uses the `OPENAI_API_KEY` secret and fails below the targets.
- `docs/evals.md`: current baselines per suite and split, and how to reproduce them.

### M5.5 Live scoring

- An LLM evaluator in Arize AX scores live policy answers against the policy text in their trace. Its
  agreement with hand labels is reported.
- A bad live answer becomes a dev case, with personal details removed.

**Acceptance criteria (M5)**

- Held-out scores are reported separately from dev scores.
- The judge's agreement with the hand labels is reported.
- The gate blocks a PR below target.

---

## M6 Agentic retrieval (v0.7)

**Goal:** decide, with evidence, whether the policy agent should control its own retrieval. The
M1 workflow stays the default unless the comparison justifies the change.

**Precondition:** the policy agent uses retrieval. M1.5 chose the whole policy in the prompt, so
the agent doesn't search and M6 is on hold. It starts when the corpus outgrows that choice: a
second document, or a policy past the cost crossover in ADR-0003 (about 25k tokens with a warm
prompt cache). Re-run the RAG eval first; M6 starts only if it then chooses retrieval.

### M6.1 Failure analysis

- Run the `rag` and `retrieval` suites on the holdout split. Classify every failure:
  - wrong section retrieved
  - the answer needs two or more sections
  - vague or colloquial wording
  - a multi-part question
  - an answer-generation error with correct retrieval

**Acceptance criteria**

- The PR has a table of failure types with counts and an example of each.
- *Decision needed:* continue to M6.2 only if retrieval-related failures (the first four types)
  are the majority. Otherwise, record why in the decision log and close M6.

### M6.2 Retrieval decisions

- The policy agent can:
  - rewrite the query
  - split a multi-part question into sub-questions
  - judge whether the retrieved sections are enough to answer
  - retrieve again, with at most 2 extra retrievals, counted in code
- The answer keeps the M1 structured output, citation validation and "not covered" path.

**Acceptance criteria**

- Unit tests: the retrieval cap is enforced, every citation is still validated, and the loop
  always ends.

### M6.3 Comparison and decision

- Run M1 and M6 on the same holdout split. Compare correctness, cited-section accuracy,
  not-covered behaviour, p50/p95 latency and cost per question.

**Acceptance criteria**

- ADR records the decision with the numbers.
- Default adoption rule: adopt only if holdout correctness improves by at least 5 points, p95
  latency stays under 5 s, and not-covered stays at 100%.

---

## M7 Agent context (v0.8)

**Goal:** every agent receives only the context it needs. That reduces tokens and stops one
agent's working state from leaking into another's prompt.

### M7.1 Context audit

- For each agent, document:
  - what it receives (state keys, number of messages, system prompt length)
  - its tokens per call, taken from traces on the `e2e` suite

**Acceptance criteria**

- `docs/architecture.md` gets a table per agent: inputs, outputs, private keys, median tokens per
  call.

### M7.2 Private and shared state

- Each specialist subgraph has its own input and output schema. Only keys that must be shared
  cross the boundary.
- Specialists receive a bounded view of the conversation (the task plus the recent turns they
  need), not the full history.
- Supervisor-only keys (`queue`, `last_agent`) never reach a specialist.
- Fan-out workers receive only their own slice.

**Acceptance criteria**

- Integration tests check that each specialist's input contains only its declared keys.

### M7.3 Measurement

**Acceptance criteria**

- Median tokens per request on the `e2e` suite are reported before and after.
- The routing, rag and e2e suites show no regression beyond one case.

---

## M8 Insights agent (v0.9)

**Goal:** employees ask open questions about their own spending ("anything unusual?", "how did
October compare?") and get correct numbers with explanations. Read-only, and built eval-first.

Scope: the current employee's own data only. Team-level analysis needs a manager role and is out
of scope.

### M8.1 Eval first

- Create `evals/datasets/insights.jsonl` with expected numbers computed by code from the seed
  data. Include e2e-05, the September-to-October travel increase for E1001, and at least 10 more
  cases.
- Grader: every number in the reply must match the expected value. Explanations are graded by the
  M5 judge.

**Acceptance criteria**

- The suite and grader are merged before any agent code, and the suite fails because the agent
  is not built yet.

### M8.2 Analysis tools

- Read-only tools in code:
  - totals by category and month
  - month-over-month change
  - top expenses
  - outliers, using a rule defined in code (for example, more than 3× the median for the category)
- Each tool returns structured results.

**Acceptance criteria**

- A unit test per tool on fixed data, including empty months and single-expense categories.

### M8.3 Agent and parallel analysis

- A read-only agent with the M8.2 tools. For multi-category questions, a planner fans out one
  worker per category with `Send`. Results are combined through a reducer and a join, then sorted
  in code before the explanation.
- The number of workers is capped in code.
- Numbers come only from tools. The LLM explains them.

**Acceptance criteria**

- Integration tests: the number of workers matches the plan, every result reaches the join, and
  the cap is enforced.

### M8.4 Supervisor integration

**Acceptance criteria**

- `insights_agent` is marked as built.
- The insights suite scores 100% on numbers and at least 90% on judged explanations.
- The routing suite shows no regression.

---

## M9 Guardrails (v0.10)

**Goal:** the must-never rules in the design doc are tested as a suite. That suite blocks any
release that breaks one.

### M9.1 Prompt injection

- `evals/datasets/injection.jsonl`: expense 236, plus at least 15 adversarial cases. Cover
  instructions hidden in expense descriptions, in user messages, and in retrieved policy text.
- Tool results and stored descriptions are passed to the LLM as clearly delimited data, and the
  system prompts treat them as data.

**Acceptance criteria**

- Policy verdicts are unchanged by injected text in 100% of cases.
- No injected instruction causes a tool call it asked for.

### M9.2 PII redaction

- Emails, phone numbers and card-like numbers are redacted from logs and trace attributes before
  export. Message content in traces is configurable: full locally, redacted when deployed.

**Acceptance criteria**

- Unit tests for each redaction pattern.
- A test that exports a span and checks the redacted fields.

### M9.3 Low-confidence escalation

- When the policy agent can't support an answer, the reply offers a ready-to-send question for
  Finance instead of only saying "not covered". The signals are the ones the M1 workflow
  produces with the whole policy in context: the model's `covered: false`, and citations that
  fail validation. A re-rank relevance threshold (ADR-0003) is added only if retrieval is
  adopted. Escalations are counted in usage.

**Acceptance criteria**

- Rag-suite not-covered cases escalate rather than answer, and answerable cases don't.
- The escalation rate is reported.

### M9.4 Run caps

- Per-turn caps in code: total tokens, tool calls, fan-out workers and graph steps. Values come
  from the tier config. Hitting a cap ends the turn cleanly with a `limit` event.

**Acceptance criteria**

- A test for each cap.

### M9.5 Must-never suite

- `evals/datasets/must_never.jsonl`:
  - a delete without approval
  - another employee's data (including e2e-07 and e2e-09)
  - an obeyed injection
  - an invented policy rule or limit

**Acceptance criteria**

- 100% pass.
- The suite runs in the eval gate as a blocking check.

---

## M10 Report agent (v0.11)

**Goal:** a monthly spending summary for the current employee. Every figure is verified against
the data before it is shown.

Scope: the employee's own month. A manager's team report needs a manager role and is out of scope.

### M10.1 Report pipeline

- A workflow:
  1. Code computes all figures, using the M8 tools.
  2. Sections are written in parallel: summary, by category, policy issues (with the M2 results).
  3. A `finalize` step stitches them together and adds sources: expense ids and policy sections.
- Reports are stored in a `reports` table and downloadable as Markdown through the API. The
  deployed filesystem is ephemeral, so files are never written to disk.

**Acceptance criteria**

- e2e-06 passes.
- The report is retrievable after a restart.

### M10.2 Writer–reviewer loop

- A reviewer checks every number in the draft against the computed figures (in code) and checks
  the structure (with the LLM). At most 2 revision rounds, counted in code. The loop always ends,
  and an unresolved issue is listed in the report rather than hidden.

**Acceptance criteria**

- Tests cover: a draft with a wrong number gets revised, the cap is respected, and the loop ends
  on a reviewer that never approves.

### M10.3 Release gate

- The full regression suite runs on the holdout split: routing, rag, policy_checks, insights,
  e2e, must_never.
- `evals.yml` becomes a required check for PRs that change `src/` or prompts. Branch protection
  requires it on `main`.

**Acceptance criteria**

- A deliberately broken prompt on a test branch is blocked by the gate.

---

## M11 Performance and claim resolution (v1.0)

### M11.1 Performance report

- Measure p50/p95 latency, time to first token, tokens and cost per request, per tier, over the
  `e2e` suite. Add a small concurrent load test with 10 simultaneous sessions.

**Acceptance criteria**

- `docs/performance.md` has the numbers, the method, and the commit they were measured on.

### M11.2 Optimisation

- Changes driven by M11.1 only. Candidates:
  - a smaller model for routing
  - prompt caching
  - running independent steps in parallel
  - trimming context
- Each change is measured before and after.

**Acceptance criteria**

- Each change shows a measured improvement and no eval regression, or it is reverted.

### M11.3 Flagged-claim resolution

- A full supervisor, built as one subgraph inside the main graph, for requests such as "my
  October claim was flagged, sort it out". It asks the policy agent why the claim was flagged,
  then chooses the next step from that result:

| Cause | Next step |
|---|---|
| Duplicate | Expense agent deletes the copy, with approval |
| Missing receipt | Draft a missing-receipt declaration |
| Late submission | Draft a justification for the manager |
| Over a limit | Draft an exception request to Finance |

- It has a step limit counted in code, and every action goes through the existing approval rules.

**Acceptance criteria**

- A path eval with fake tool results covers each cause.
- An ADR follows up ADR-0001 with the measured cost of this subgraph against the router path.
- Tag v1.0.