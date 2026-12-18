# Web API

Start the server:

```bash
uvicorn expense_compliance.api.main:create_app --factory --port 8000
```

The server needs `DATABASE_URL` and `JWT_SECRET`, and refuses to start without them. FastAPI lists
every endpoint and its request body at http://localhost:8000/docs.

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
| `done` | The end of the run |

The `X-Thread-Id` response header names the conversation. Send it back as `thread_id` to continue
the conversation.

## Approving a delete

When a run ends with `interrupt`, send the decision:

```bash
curl -N -b cookies.txt -X POST localhost:8000/api/v1/resume -H 'content-type: application/json' \
  -d '{"thread_id": "<X-Thread-Id>", "decision": "approve"}'
```

Use `"decision": "reject"` and an optional `"reason"` to keep the expense. The server returns 409
for a new message while an approval waits, and for a resume with nothing to approve.

## Conversations

| Endpoint | Result |
| --- | --- |
| `GET /api/v1/threads` | The conversations, newest first |
| `GET /api/v1/threads/{thread_id}` | The messages, their citations and any waiting approval |
| `PATCH /api/v1/threads/{thread_id}` | Renames the conversation. The body is `{"title": ...}`. |
| `DELETE /api/v1/threads/{thread_id}` | Deletes the conversation. Saved expenses stay. |
| `GET /api/v1/me` | The username and tier, the employee's id, name and title, the model, and the employees the account can switch to |

Every request acts for the employee in the session cookie; an `employee_id` in a request body is
ignored. Conversations and their titles are kept in Postgres and survive a restart.

Each conversation belongs to one session and one employee. A conversation of another session or
employee returns 404 `Conversation not found.` on `/chat`, `/resume` and every `/threads` route,
the same as one that does not exist.

## Sample data and employees

Each login gets its own copy of the sample expenses (a sandbox). Changes in one session never
show in another.

| Endpoint | Result |
| --- | --- |
| `POST /api/v1/reset` | Deletes the session's conversations and restores the sample expenses. Returns 204. The session stays the same. |
| `POST /api/v1/auth/employee` | Presenter only. The body is `{"employee_id": ...}`, one of `E1002` or `E1003`. Sets a new cookie for the same session. |

`demo` acts as E1001 Priya Sharma. `presenter` starts as E1002 Daniel Okafor and can switch to
E1003 Mei Lin. The switch returns 403 `Only the presenter account can switch employees.` for
`demo`, and 422 `Choose one of: E1002, E1003.` for any other id.
