# Web API

Start the server:

```bash
uvicorn expense_compliance.api.main:create_app --factory --port 8000
```

FastAPI lists every endpoint and its request body at http://localhost:8000/docs.

## Streaming a reply

```bash
curl -N -X POST localhost:8000/api/v1/chat -H 'content-type: application/json' \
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
curl -N -X POST localhost:8000/api/v1/resume -H 'content-type: application/json' \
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
| `GET /api/v1/me` | The current employee's name and title, and the model |

Every request acts for the `CURRENT_EMPLOYEE_ID` employee until sign-in arrives. With
`DATABASE_URL` set, conversations and their titles are kept in Postgres and survive a restart.
Without it, the server keeps them in memory, so a restart clears them.
