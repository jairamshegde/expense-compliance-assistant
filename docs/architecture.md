# Architecture

## System

```mermaid
flowchart LR
    browser["Browser<br/>React web client"]
    subgraph render["Render: one Docker web service"]
        api["FastAPI<br/>/api/v1 and the built web client"]
        agents["LangGraph supervisor<br/>expense agent, policy agent"]
    end
    neon[("Neon Postgres<br/>users, sandboxes, expenses,<br/>threads, usage, checkpoints")]
    llm["OpenAI<br/>(DeepSeek as the presenter's fallback)"]

    browser -- "HTTPS, session cookie,<br/>Server-Sent Events" --> api
    api --> agents
    api -- "psycopg 3" --> neon
    agents -- "checkpoints" --> neon
    agents -- "one API key per tier" --> llm
```

- One container serves the API and the static web client. It listens on Render's `$PORT`
  behind Render's TLS proxy.
- Postgres holds the application tables and LangGraph's checkpoints, so a restart loses no
  conversation and no pending approval ([ADR-0006](adr/0006-persistence.md)).
- Each tier calls the model with its own key and limits ([ADR-0007](adr/0007-authentication-and-tiers.md)).
  Every provider account has a hard spending cap.
- On start, the container runs `alembic upgrade head` and `scripts/seed_users.py`, then
  uvicorn (`scripts/start.sh`).

## One request

The path of a delete, from login to the streamed reply.

1. **Login.** `POST /api/v1/auth/login` checks the password with argon2.
   - Limits come first: 10 failed attempts per address in 15 minutes, and for the demo, 3 logins
     per address per day and the daily token ceiling.
   - The address is the entry Cloudflare appended to `X-Forwarded-For`, three places from the
     right: the proxies behind Cloudflare each append one more (`TRUSTED_PROXY_HOPS=3`). An
     entry the client wrote is never used. A request with fewer entries is counted under the
     proxy's own address, so a short chain makes the limits stricter, never looser.
   - A demo login creates a sandbox with a private copy of the sample expenses. A presenter login
     reopens its latest sandbox, or creates the first one. The response sets an HttpOnly,
     Secure, SameSite=Lax cookie holding a JWT with `sub`, `tier`, `employee_id`, `sid`,
     `provider` and `ver`.
2. **Identity.** On every later request, `current_user` checks the JWT's signature and expiry,
   and checks that `ver` matches the account's `token_version`.
   - The employee and the sandbox come from the token only, never from the request body.
3. **Chat.** `POST /api/v1/chat` runs its checks before any model call:
   - the message is capped at 200 tokens;
   - the thread must belong to this session and employee, or the answer is 404;
   - the session's turns and the account's daily tokens are checked;
   - only one run per session at a time.

   The run then streams as Server-Sent Events.
4. **Routing.** The supervisor's router asks the model for a structured plan: which agents
   handle the message, or a direct reply.
5. **Agent and tool.** The expense agent calls `delete_expenses`.
   - The tool node calls `interrupt()` before anything changes. LangGraph saves a checkpoint in
     Postgres.
   - The stream sends an `interrupt` event with the expense records, then `done`.
6. **Approval.** The client shows the expenses. `POST /api/v1/resume` sends the decision. The
   graph resumes from the checkpoint, on the provider the conversation started with, even after
   a restart.
   - The decision is first written to the `approvals` table, with a copy of the expenses.
   - Approved: the tool deletes the expenses.
   - Rejected: the tool's `ToolMessage` tells the agent what to do next.
7. **Reply.** The agent's answer streams as `token` events, then `done`. Token usage from every
   model call of the run is added to the session's daily count, also when the run fails or is
   stopped.

When a run breaks after an expense was saved or deleted, the change stays. The API reads the
finished steps from the checkpoint and writes what was done into the conversation. See
"When a run breaks" in [api.md](api.md).

Adding an expense follows the same path. In step 5, the add tool runs the policy checks in code
before it saves, and the agent explains the result. A policy question goes to the policy agent,
which answers from the policy document with cited sections that code checks.
