# Web API

Start the server:

```bash
uvicorn expense_compliance.api.main:create_app --factory --port 8000
```

The server needs `DATABASE_URL`, `JWT_SECRET`, and each tier's model and key (`MODEL_DEMO`,
`API_KEY_DEMO`, `MODEL_PRESENTER`, `API_KEY_PRESENTER`), and refuses to start without them. FastAPI lists
every endpoint and its request body at http://localhost:8000/docs.

Every response has an `X-Request-Id` header. The server logs one JSON object per line, and the
lines of a request carry the same id as `request_id`. An id sent by the client is ignored.

## Logging in

```bash
curl -c cookies.txt -X POST localhost:8000/api/v1/auth/login -H 'content-type: application/json' \
  -d '{"username": "demo", "password": "<DEMO_PASSWORD>"}'
```

| Endpoint | Result |
| --- | --- |
| `POST /api/v1/auth/login` | Sets the `session` cookie and returns the username, tier and employee id |
| `POST /api/v1/auth/logout` | Clears the cookie. Other sessions of the same account stay valid. |

The cookie is HttpOnly, Secure and SameSite=Lax, and lasts 1 hour for `demo` and 8 hours for
`presenter`. Every other `/api/v1` route needs it and returns 401 `Log in to continue.` without
a valid one. A wrong username or password is 401 `Wrong username or password.` After 10 failed
logins from one IP address in 15 minutes, login returns 429 for 15 minutes, even with the right
password.

`demo` logins have two more limits, checked after the password: 3 logins per IP address per UTC
day (429 `This network has used today's 3 demo logins. Try again tomorrow.`), and none once the
account has used its daily tokens (429 `The demo has reached today's usage limit. Try again
tomorrow.`).

The examples below pass the cookie with `-b cookies.txt`. curl sends a Secure cookie to
`localhost` over http.

## Streaming a reply

```bash
curl -N -b cookies.txt -X POST localhost:8000/api/v1/chat -H 'content-type: application/json' \
  -d '{"message": "Add 4 for coffee at lunch today"}'
```

`POST /api/v1/chat` and `POST /api/v1/resume` stream Server-Sent Events:

| Event | Data |
| --- | --- |
| `route` | The agents the supervisor picked |
| `tool_call` | The tool call id, the tool name and its arguments |
| `tool_result` | The tool call id, the tool name and its output |
| `token` | The reply id and the next piece of text. A new id starts a new reply. |
| `citations` | The policy sections the reply cites |
| `interrupt` | A delete that waits for approval |
| `error` | A safe error message |
| `limit` | A limit stopped the turn before it ran: `which` (`turns` or `daily_tokens`) and a message |
| `done` | The end of the run |

### When a run breaks

| Failure | `error` message |
| --- | --- |
| An expense was already saved or deleted | What was done, such as `Saved: $72.00 for dinner. I couldn't finish the reply, but this is done. You don't need to ask for it again.` |
| The reply to an approval fails and nothing was deleted | `I couldn't finish the reply. No expenses were changed.` |
| The model provider is down, busy or slower than 30 s, after 2 retries | `The AI service isn't responding. Please try again in a minute.` |
| The run reaches its graph step limit | `This request needed too many steps. Try asking for one thing at a time.` |
| Anything else | `Something went wrong. Please try again.` |

The first match applies. The first two messages are also written to the conversation, so the next
turn knows about them. A tool that fails does not end the run: its `tool_result` holds an `error`,
and the assistant explains it.

Closing the connection stops the run. Expenses it had already changed stay changed, and the
conversation shows the same message when it is loaded again. A save that is running at that moment
still completes, but the conversation does not mention it.

A message or resume reason over 200 tokens is refused with 422 `Keep your message under 200
tokens.` before any model call.

## Limits

Each tier runs on its own model and API key:

| Setting | demo | presenter |
| --- | --- | --- |
| Reasoning effort | low | high |
| Max output tokens per reply | 800 | 4,000 |
| Chat messages per session | 7 | no limit |
| Tokens per day, all sessions of the account | 500,000 | 2,000,000 |
| Graph steps per run | 15 | 40 |

A chat message counts as one turn, also when its run fails or is stopped. A resume is not a turn,
but its tokens count. A reset keeps the count. When a limit is reached, `/chat` (and `/resume`,
for the daily tokens) answers with `limit`, then `done`, and nothing runs. `GET /api/v1/me`
returns `turns_left`, or `null` for `presenter`.

The `X-Thread-Id` response header names the conversation. Send it back as `thread_id` to continue
the conversation.

## Approving a delete

When a run ends with `interrupt`, send the decision:

```bash
curl -N -b cookies.txt -X POST localhost:8000/api/v1/resume -H 'content-type: application/json' \
  -d '{"thread_id": "<X-Thread-Id>", "decision": "approve"}'
```

Use `"decision": "reject"` and an optional `"reason"` to keep the expense. The server returns 409
for a new message while an approval waits, for a resume with nothing to approve, and for a
message or resume while the same session still has a reply being written.

### Audit trail

`GET /api/v1/approvals` lists the decisions of the session's employee, newest first:

| Field | Meaning |
| --- | --- |
| `thread_id`, `tool_call_id` | The delete that was decided. Each has one row. |
| `decision`, `reason` | `approve` or `reject`, and the reason if one was given |
| `expense_ids` | Every id the delete asked for, found or not |
| `expenses` | A copy of the expenses found, as they were at the decision |
| `decided_at` | When, in UTC |

The row is written before the delete. If it can't be written, nothing is deleted and the approval
still waits. A row records the decision, not whether the delete then worked. Rows stay after the
conversation is deleted or the session is reset.

## Conversations

| Endpoint | Result |
| --- | --- |
| `GET /api/v1/threads` | The conversations, newest first |
| `GET /api/v1/threads/{thread_id}` | The messages, their citations and any waiting approval |
| `PATCH /api/v1/threads/{thread_id}` | Renames the conversation. The body is `{"title": ...}`. |
| `DELETE /api/v1/threads/{thread_id}` | Deletes the conversation. Saved expenses stay. |
| `GET /api/v1/me` | The username and tier, the employee's id, name and title, the model, the chat messages left (`turns_left`), the model for new conversations (`provider`: `primary` or `fallback`), whether the presenter can switch to a fallback (`fallback_available`), and the employees the account can switch to |

Every request acts for the employee in the session cookie; an `employee_id` in a request body is
ignored. Conversations and their titles are kept in Postgres and survive a restart.

Each conversation belongs to one session and one employee. A conversation of another session or
employee returns 404 `Conversation not found.` on `/chat`, `/resume` and every `/threads` route,
the same as one that does not exist.

## Sample data and employees

Each demo login gets its own copy of the sample expenses (a sandbox), so changes in one demo
session never show in another. A presenter login reopens the account's latest sandbox, with its
conversations and expenses.

| Endpoint | Result |
| --- | --- |
| `POST /api/v1/reset` | Deletes the session's conversations and restores the sample expenses. Returns 204. The session stays the same. |
| `POST /api/v1/auth/employee` | Presenter only. The body is `{"employee_id": ...}`, one of `E1002` or `E1003`. Sets a new cookie for the same session. |

`demo` acts as E1001 Priya Sharma. `presenter` starts as E1002 Daniel Okafor and can switch to
E1003 Mei Lin. The switch returns 403 `Only the presenter account can switch employees.` for
`demo`, and 422 `Choose one of: E1002, E1003.` for any other id.

## Fallback model

| Endpoint | Result |
| --- | --- |
| `POST /api/v1/auth/provider` | Presenter only. The body is `{"provider": "primary"}` or `{"provider": "fallback"}`. Sets a new cookie for the same session and employee. |

New conversations use the chosen model. A conversation stays on the model it started with, also
after a switch. The switch returns 403 `Only the presenter account can switch models.` for `demo`,
and 422 `No fallback model is configured.` when the server has none. A chat or resume on a
conversation started on a fallback model that is no longer configured returns 409.
