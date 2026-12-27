# ADR-0007: Authentication and tiers

Status: Accepted · Date: 2026-12-17

## Context

The web app goes public as a demo. Until now every request acted for one employee from config.
Visitors need a shared demo account that works without sign-up. The owner needs a separate
account for live demos that visitors can never lock out. Identity must come from the server,
never from the request body (architecture invariant 1).

The API already keeps expenses and conversations in Postgres when `DATABASE_URL` is set
(ADR-0006). Users, sandboxes and usage limits are new state that must survive a restart.

## Options

| Option | How | Problem |
|---|---|---|
| Bearer token in a header | The client stores the JWT and sends `Authorization` | The token sits in JavaScript storage, where an injected script can read it |
| **JWT in an HttpOnly cookie** | The server sets the cookie; the browser sends it | Needs SameSite and Secure flags; `localhost` must count as secure in development |
| Server-side sessions table | A random id in the cookie, the session in Postgres | A database read on every request for state the signed token already carries |

| Option | How | Problem |
|---|---|---|
| **The API requires Postgres** | Users, sandboxes and usage live only in Postgres; offline tests use small fakes | The API cannot run without a database |
| Keep a no-database API mode | In-memory users, sandboxes and usage, a JSON file per sandbox | Every store written twice, for a mode nobody deploys |

## Decision

**A signed JWT (HS256) in an HttpOnly, Secure, SameSite=Lax cookie.** The claims are `sub`,
`tier`, `employee_id`, `sid` (the sandbox), `ver`, `iat` and `exp`. A token lasts 1 hour for the
demo tier and 8 hours for the presenter tier. `JWT_SECRET` must be at least 32 characters, and
the API does not start without it.

**Every `/api/v1` route except login needs a valid token.** The `current_user` dependency checks
the signature, the expiry, and that `ver` matches the user's `token_version`. Any failure is a
401. The agent's employee comes from the token on every request.

**Passwords are hashed with argon2 (`argon2-cffi`).** bcrypt reads only the first 72 bytes of a
password. An unknown username still runs one hash check and gets the same message as a wrong
password, so the answer does not reveal which usernames exist.

**Two seeded accounts, no sign-up.** `scripts/seed_users.py` creates `demo` and `presenter` from
`DEMO_PASSWORD` and `PRESENTER_PASSWORD`. A changed password raises `token_version`, which ends
that account's open sessions.

**Logout clears the cookie only.** It does not raise `token_version`: the demo account is shared,
so that would log out every visitor.

**10 failed logins per IP address in 15 minutes, counted in memory.** After that, even the right
password gets a 429 until the window passes.

**The web API requires Postgres.** The terminal client and the evals keep the JSON file and
memory.

**Each session works in a sandbox, and each conversation has an owner.** A demo login creates a
`sandboxes` row and copies the seed expenses into it with new ids. A presenter login reopens the
account's latest sandbox, with its conversations and expenses, and creates one only when there is
none. Presenter logins on two devices therefore share one sandbox, and a reset on one clears
both. Every expense query is limited to the token's `sid`. A conversation belongs to one `sid`
and one employee; any other owner gets 404. `POST /api/v1/reset` deletes the session's
conversations and checkpoints and refills its expenses under the same `sid`. The presenter can switch between E1002 and E1003 in the same sandbox, which shows
that data is separated by employee too.

**Each tier runs on its own graph, model and API key, with its own limits.** `API_KEY_DEMO` and
`API_KEY_PRESENTER` belong to separate OpenAI projects, and the API does not start without both;
there is no fallback to another key. The owner sets a monthly hard limit on the demo project, so
the demo's worst case is a known amount. Every user message is capped at 200 tokens before any
model call. A `usage` table counts chat messages and tokens per session and UTC day, recorded
from every model call of a run, also when the run fails or is stopped. The demo gets 7 messages
per session and 3 logins per IP address per day; each account has a daily token ceiling. A
reached limit answers with a `limit` event, not an error.

**The presenter can switch new conversations to a fallback model.** When
`FALLBACK_PROVIDER_PRESENTER`, `FALLBACK_MODEL_PRESENTER` and `FALLBACK_API_KEY_PRESENTER` are all
set, startup builds a third graph on the same checkpointer. `POST /api/v1/auth/provider` re-issues
the cookie with a `provider` claim (`primary` or `fallback`), which picks the graph for new chats.
Each conversation stores the provider it started on (`threads.provider`), and a chat or resume on
it runs there: OpenAI's encrypted reasoning and DeepSeek's `reasoning_content` cannot be swapped
(ADR-0002), and a pending approval must finish on the model that asked for it. The switch is
manual. An automatic switch on errors would hide a broken key during a demo and could move a
conversation mid-run.

## Consequences

- **A stolen token works until it expires.** Changing the account's password ends it sooner.
- **The failed-login counter resets on restart.** Accepted while the app runs as one process.
- **Local login needs a browser that treats `localhost` as secure** (Chrome, Firefox), because
  the cookie is Secure.
- **The demo password is public.** The account is shared on purpose; the per-session,
  per-address and daily limits, and the hard limit on its API project, bound what a visitor can
  spend.
