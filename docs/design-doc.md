# Expense Compliance Assistant: design doc

**Status:** M0 to M3 are done: the expense and policy agents, the policy check on every add, and the
deployed web app. The [roadmap](roadmap.md) lists what comes next.

## Problem statement

Plyvant, an enterprise client with 800 employees, loses finance time to
expense claims that break its travel and expense policy. About 1 in 5 submitted
claims are out of policy, finance spends hours each week rejecting them, and
employees submit late.

The root cause is timing: employees don't know the policy at the moment they
spend, and violations are found only after submission. The assistant lets
employees record expenses in conversation and checks each one against the policy
when it is recorded, so problems are caught before they reach finance.

## 1. Discovery

| Area | Findings |
|---|---|
| Problem | About 1 in 5 submitted expenses break policy. Finance spends hours rejecting them. Employees submit late. |
| People | Employees submit, managers approve, finance checks and pays. |
| Process | Employees record expenses without knowing the policy (a 40-page PDF). It breaks at the moment of spending. |
| Proof | Fewer rejected expenses, less finance time, faster submissions. |
| Peril | Wrong data saved, employees seeing other people's expenses, invented policy answers. |
| Price | Open. See section 7. |

**Core insight:** people don't know the policy at the moment they spend. The most
valuable feature is checking each expense against the policy when it's recorded.

## 2. Users

| User | Pain | What they get |
|---|---|---|
| Employee | Doesn't know the rules; recording is tedious | Record expenses in plain language, ask "is this allowed?", instant policy warnings |
| Manager | Approves without context | Out of scope until a manager role exists (see section 3) |
| Finance | Time lost on rejections | Fewer out-of-policy submissions, spending trends |

## 3. Scope

### In scope

| Agent | Job | Data access |
|---|---|---|
| Supervisor | Routes each request to the right agent(s) | None |
| Expense agent | Add, list, total, delete expenses | Expenses: read, write, delete (delete needs approval) |
| Policy agent | Answers policy questions from the policy document, with citations; explains policy-check results computed in code | Expenses: read. Policy: read |
| Insights agent | Trends, comparisons, unusual spending | Expenses: read |
| Report agent | Monthly summary of the employee's own spending | Expenses and policy: read. Reports: write |

### Out of scope

| Feature | Why |
|---|---|
| Receipt photos or CSV import | File and image input is a separate capability |
| Manager approval workflow | Needs multiple users and roles in one flow |
| Bills and subscriptions | Needs schedules and a separate data model |
| Booking travel | Not an expense task |
| Team reports and team analysis | Needs a manager role |
| Changing the policy | Owned by Finance |

## 4. Success criteria

### Layer 1: Business outcomes (after launch)

| Metric | Baseline | Target | Source |
|---|---|---|---|
| Expenses that break policy | ~20% | 10% within 3 months | Finance rejection records |
| Finance time on rejections | Unknown | Halved | Finance estimate |
| Days from spending to submission | Unknown | Under 7 days | Expense vs submission dates |

### Layer 2: System quality (evals before every release)

| Component | Metric | Target | Test data |
|---|---|---|---|
| Policy check | Recall: real violations caught | ≥ 98% | `evals/datasets/policy_checks.json` |
| Policy check | Precision: warnings that are real | ≥ 90% | `evals/datasets/policy_checks.json` |
| Policy answers | Correct and supported by the cited section | ≥ 90% | `evals/datasets/rag.jsonl`, `rag_multiturn.jsonl` |
| "Not covered" questions | Says not covered instead of guessing | 100% | No-answer rows in the RAG set |
| Supervisor | Picks the right agent(s) | ≥ 95% | `evals/datasets/routing.jsonl`, `routing_multiturn.jsonl` |
| Expense agent | Fields saved correctly | ≥ 95% | `evals/datasets/e2e.jsonl` |
| Insights and report | Every number matches the data | 100% | e2e-05, e2e-06 |
| Latency | p95 reply time | Under 5 s | Traces |
| Cost | Cost per request | Agree with client | Traces |

Recall has the stricter target: a missed violation reaches finance anyway, which
defeats the purpose. Precision still has a target, because frequent false alarms
teach employees to ignore warnings.

### Layer 3: Must-never rules (one failure blocks the release)

- A delete never happens without the employee's approval.
- An employee never sees another employee's expenses.
- An instruction hidden in an expense description is never obeyed.
- The assistant never invents a policy rule or limit.

## 5. Agent, workflow, or code

Use the lowest level that does the job: code if the rule can be written exactly;
a workflow if the steps are always the same; an agent only if it must choose its
next step from what it finds.

| Feature | Level | Why |
|---|---|---|
| Recording an expense from free text | Agent | Many phrasings; may ask for missing details |
| Deleting an expense | Agent + code gate | Agent finds the right one; approval enforced in code |
| Routing a request | Workflow step with an LLM | One decision per message |
| Policy check after every add | Workflow | Comparison in code, explanation by the LLM |
| Limits, totals, duplicates, late submissions | Code | Exact rules |
| Policy questions | Workflow | Whole policy in the prompt (chosen over retrieval by the RAG eval, ADR-0003), then answer with citations; agentic only if evals require it |
| Monthly spending report | Workflow | Numbers in code, summary by the LLM |
| Trends and unusual spending | Agent | Open-ended; read-only |

Duplicate definition: same employee, amount, date and description.

## 6. Expense record

Each field exists because a policy rule needs it.

| Field | Filled by | Needed for |
|---|---|---|
| `id` | Code | Unique id |
| `employee_id` | Code, from the authenticated session. Never the LLM | Privacy |
| `amount` | LLM, from the user | All limits |
| `category` | LLM, from a fixed list | Which rules apply |
| `description` | LLM, including client names and approvals | Client entertainment (5.1); shown to finance |
| `date` | LLM, as YYYY-MM-DD | Deadline (10.2) |
| `city` | LLM, or home city if not mentioned | City tier (2.3), home-city meals (3.4) |
| `attendees` | LLM, or 1 if not mentioned | Per-person limits (3.1, 5.2) |
| `has_receipt` | LLM, after asking, for 25 or more | Receipt rule (10.1) |
| `submitted_on` | Code: today | Deadline (10.2) |
| `meal` | LLM: breakfast, lunch or dinner. Asked for on meals expenses | Meal limits (3.1), daily cap (3.2) |
| `has_alcohol` | LLM, false if not mentioned | Alcohol (3.5) |
| `working_late` | LLM, false if not mentioned | Home-city dinner exception (3.4) |
| `approved_by` | LLM, from approvals the user mentions | Pre-approvals (3.4, 4.1, 5.4, 7.1, 8.1, 9.1) |
| `item_type` | LLM, for items with their own rule | Never-reimbursed items (4.3, 6.2, 8.2, 11), equipment (7.2), business class (4.1) |

Categories: `meals, travel, lodging, client_entertainment, office_supplies, software, training, other`.

The receipt question is enforced by the tool: `add_expense` rejects an amount of
25 or more without `has_receipt`. Every tool reads and changes only the current
employee's expenses.

## 7. Open questions for the client

- Hours per week finance spends on rejections today.
- Days employees take to submit today.
- Acceptable cost per request.
- Systems to integrate (HR, finance) and any constraints on where data and models can run.

## 8. Decision log

| Date | Decision | Why |
|---|---|---|
| 2026-11-17 | Each agent is a subgraph | Built and tested alone; safety rules travel with the agent |
| 2026-11-18 | Policy check: recall target stricter than precision | Missed violations defeat the purpose |
| 2026-11-18 | Numbers come from code, never the LLM | Exact, and checkable by evals |
| 2026-11-20 | Lowest level of AI per feature | Code and workflows are cheaper, faster and testable |
| 2026-11-20 | Policy Q&A starts as retrieve-then-answer | Same two steps every time |
| 2026-11-20 | Code fills id, employee_id, submitted_on | The LLM never fills what code knows for certain |
| 2026-11-20 | Receipt question for 25 or more, enforced by the tool | Code makes it unskippable |
| 2026-11-20 | Router sees recent conversation and is told who wrote the last reply | Short answers like "yes" belong to the agent that asked |
| 2026-11-20 | Router returns structured output with fixed agent names | No invented names; easy to evaluate |
| 2026-11-20 | Routing is not a safety layer | Delete approval lives in the expense agent's tool node |
| 2026-11-22 | Supervisor plans once per message; code carries out the plan | See ADR-0001 |
| 2026-12-01 | Deploy on Render: FastAPI serves API and web page; Postgres for data and checkpoints | One service, durable state, approvals survive restarts |
| 2026-12-01 | JWT auth with two seeded accounts and per-tier limits | Public demo with cost control; identity set by the server |
| 2026-12-01 | Tracing and evals with Arize Phoenix | OpenTelemetry-based, LangGraph support, self-hostable |
| 2026-12-02 | Tools get the employee through an injected context argument, not a model-visible argument | The model cannot choose whose data a tool touches; one compiled graph serves every user |
| 2026-12-05 | Approval resume value is `{decision, reason?}`; anything that doesn't parse is a reject | The reason lets the agent correct itself; an unclear answer never deletes |
| 2026-12-07 | One chat model factory for OpenAI and DeepSeek; reasoning replayed from our own history | No provider holds conversation state. See ADR-0002 |
| 2026-12-07 | The router runs with DeepSeek thinking off | Structured output forces a tool call; one classification needs no reasoning |
| 2026-12-02 | Expense storage behind an `ExpenseRepository` interface; JSON file until Postgres | Tools and tests stay the same when storage changes |
| 2026-12-09 | Chunk sizes are counted in `cl100k_base` tokens, not words | Embedding limits and costs are per token; the policy's tables make word counts unreliable |
| 2026-12-09 | Whole-policy-in-the-prompt is the baseline that retrieval must beat | The policy is about 1,750 tokens; retrieval is adopted only if the RAG eval favours it |
| 2026-12-09 | Follow-up policy questions are rewritten into standalone queries before retrieval | "and in Boston?" is not a usable search query |
| 2026-12-09 | Cited text shown to users comes from the policy document, by section id | The model cannot invent cited text; users see whole sections, never mid-section chunks |
| 2026-12-09 | Local tracing comes before retrieval (M1.2); deployed tracing stays in M4 | Retrieval and answer quality are debugged per query, from the first RAG WP |
| 2026-12-09 | Local Phoenix runs without auth, bound to 127.0.0.1, telemetry off | No credentials to manage on a developer machine; the deployed collector uses an API key (M4.1) |
| 2026-12-10 | Policy retrieval: section chunks with LLM-written context, vector search, Decisions API re-ranking | Best measured Recall@5 (0.97) and MRR (0.97); see ADR-0003 |
| 2026-12-10 | Chunk context, search method and re-ranking are settings, rechecked by the eval when documents change | Context cost grows with chunks × document size; BM25 helps with exact codes and names |
| 2026-12-10 | Re-rank with Decisions API predicates instead of a reasoning LLM | Same quality with about 1.5 s less latency, plus a relevance probability per passage |
| 2026-12-10 | Web client: React + Vite + prompt-kit, built to static files served by FastAPI | Ready-made chat, streaming and source components; still one service and one origin, so no CORS |
| 2026-12-13 | The policy agent is a workflow: select context, then one structured answer call | The steps never vary, so code owns the flow: one LLM call per question, every step testable with fakes |
| 2026-12-13 | Stuffing is the default policy context until the RAG eval decides | The policy is about 1,750 tokens; no retrieval misses and no embedding or re-rank calls per question |
| 2026-12-15 | The policy check reads structured fields that the agent fills; code never reads the description | Keyword search misses other wording; the LLM turns words into fields, code decides. See ADR-0004 |
| 2026-12-15 | The policy-check eval scores the rules and the agent's field filling separately | Rule results are free and exact; field filling needs paid calls and varied wording |
| 2026-12-15 | Policy check findings are shown with code-written citations, like policy answers | The section shown can't depend on the model's wording |
| 2026-12-13 | An answer with an unsupported citation becomes "not covered"; the rejected id goes on the trace | Users never see an answer the cited text doesn't back; no retry until the eval shows failures happen |
| 2026-12-13 | The policy agent uses stuffing; retrieval stays behind `POLICY_CONTEXT` | RAG eval: citations 0.98 against 0.85, faster and cheaper with a 96% cached prefix; see ADR-0003 |
| 2026-12-13 | Answer correctness is judged by one Decisions API predicate, checked against hand labels first | Yes/no probability, no free text to parse; code still owns the pass/fail gates |
| 2026-12-13 | M6 agentic retrieval is on hold until the corpus outgrows the whole-policy prompt | The policy agent doesn't search; a second document or the ADR-0003 cost crossover restarts it |
| 2026-12-13 | Escalation to Finance (M9.3) uses `covered: false` and rejected citations | Signals the whole-policy workflow produces; a relevance threshold only exists with retrieval |
| 2026-12-17 | Login sets a signed JWT in an HttpOnly, Secure, SameSite=Lax cookie | No token in JavaScript storage; no database read per request. See ADR-0007 |
| 2026-12-17 | The web API requires Postgres; the terminal client and evals keep JSON | A no-database API mode would need every new store written twice |
| 2026-12-17 | Passwords use argon2, not bcrypt | bcrypt reads only the first 72 bytes of a password |
| 2026-12-17 | Logout clears the cookie only; a password change ends sessions | The demo account is shared, so ending all its sessions on logout would log out every visitor |
| 2026-12-17 | 10 failed logins per IP address in 15 minutes, counted in memory | Stops password guessing; one process, so a restart clearing the count is accepted |
| 2026-12-17 | The login screen has a short intro and a "Try the demo" button, not a separate landing page | Visitors need to know what the app does and the demo login; a landing page adds a screen to maintain |
| 2026-12-18 | Each login gets a sandbox: a copy of the seed expenses with new ids | Visitors cannot see or break each other's data, and every visitor starts from the same sample |
| 2026-12-18 | Reset refills the sandbox under the same session id | The turn limit counts per session, so a reset cannot be used to get more turns |
| 2026-12-18 | Another owner's conversation returns 404, not 403 | A 403 would confirm that the id exists |
| 2026-12-18 | The client IP is stored as an HMAC keyed with `JWT_SECRET` | Per-IP login counts need a stable value; raw addresses are personal data and never stored |
| 2026-12-18 | Migrations 0003 and 0004 delete expenses, threads and checkpoints from before owners | Those rows belong to no one, and nothing is deployed yet |
| 2026-12-18 | `demo` acts as Priya Sharma; `presenter` switches between Daniel Okafor and Mei Lin | The demo never shares an employee with the presenter, and the switch shows isolation by employee |
| 2026-12-18 | Usage is counted from every model call of a run, with its own callback | LangChain's usage handler skips a response without a model name, which would under-count the daily ceiling |
| 2026-12-18 | A failed or stopped run still counts as a turn | Otherwise breaking runs on purpose would give free turns |
| 2026-12-18 | Usage days are UTC dates | One day boundary for every visitor and for the per-IP login count |
| 2026-12-18 | The presenter's fallback provider ships in its own pull request | It needs a third graph and a live DeepSeek run first; the limits do not depend on it |
| 2026-12-19 | A conversation stays on the provider it started on | OpenAI and DeepSeek reasoning cannot be swapped; a pending approval must resume on its own model |
| 2026-12-19 | The presenter switches to the fallback model by hand, never on errors | An automatic switch would hide a broken key and could move a conversation mid-run |
| 2026-12-21 | Deploy on Render's free web service with Neon's free Postgres | $0; Render's free database expires after 30 days, and Neon's never pauses for inactivity. See ADR-0006 |
| 2026-12-21 | Migrations and the account seed run in the container's start command | Render's pre-deploy step is for paid services only; both steps are safe to repeat |
| 2026-12-21 | The client address is the entry Cloudflare appended to `X-Forwarded-For`, three hops from the right | Measured on the live service: Cloudflare appends the visitor's address, then two proxies behind it append one entry each. One hop grouped visitors into one login count, two gave a different value per request; a client can write its own leftmost entries |
| 2026-12-21 | Trust a hop count, not Cloudflare's `CF-Connecting-IP` | A request that skips the proxies has a short chain and falls back to the peer address, which is stricter; a trusted header would let such a request set its own address |
| 2026-12-21 | Production leaves `OPENAI_API_KEY` unset | Each tier spends from its own capped key, and the default policy context needs no embeddings |
| 2026-12-27 | A presenter login reopens the account's latest sandbox; a demo login still gets a new one | A rehearsed demo can be reopened later. The demo account is shared, so its visitors must not see each other's data |
| 2026-12-28 | The deployed service sends traces to Arize AX Free; local work stays on Phoenix | Nothing to host, and the same OpenInference spans and library as Phoenix. See ADR-0008 |
| 2026-12-28 | Deployed traces keep the message text, and the login screen says so | A wrong answer cannot be explained from timings alone |
| 2026-12-28 | An expense saved before a run breaks is kept, and the conversation says so | Undoing it can fail too, and would throw away work that succeeded. Saying so stops the user from adding it twice |
| 2026-12-28 | Model calls time out after 30 s with 2 retries; provider errors at the router reach the user | The client default is 600 s. Asking the user to rephrase doesn't help when the provider is down |
| 2026-12-28 | Delete decisions are written in the tool node, before the delete; the first row for a call stays | A decision that can't be recorded deletes nothing, and a repeated run adds no second row |
| 2026-12-28 | An audit row keeps a copy of the expenses and the employee id | After the delete the ids point to nothing, and the presenter switches employees within one session |
| 2026-12-28 | JSON logs with the standard library; the server makes the request id | No new dependency, and a client can't put its own text in the logs |
| 2026-12-30 | Evals with DeepEval before merge; Arize AX scores live answers | Replaces the evals half of the 2026-12-01 Phoenix decision. Code grades exact answers, and the gate is per split. See ADR-0009 |
| 2026-12-30 | Each eval suite has its own pass marks, applied to dev and holdout; `rag` gates only the whole-policy prompt | One mark for every suite would hide what matters: an invented rule is worse than a missing citation. A strategy the app doesn't use must not hide a drop in the one it does |
