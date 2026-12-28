# ADR-0008: Deployed tracing

Status: Accepted · Date: 2026-12-28

## Context

Local work sends traces to Phoenix in `docker compose` (M1.2). The deployed service had no
tracing, so a wrong or slow reply on the live site could not be explained. It runs on Render's
free plan with 512 MB of memory, and the budget is $0.

## Options

| Option | How | Problem |
|---|---|---|
| **Arize AX Free** | The same OpenInference spans, sent over HTTPS | 25,000 spans and 1 GB a month, kept for 15 days; a different UI from local Phoenix |
| Hosted Phoenix | An API key and the Phoenix endpoint | Missing from Arize's current pricing page and Phoenix's documentation index |
| Self-hosted Phoenix | A second service with its own storage and login | More to run and secure, and the free plan's memory is probably too small |

## Decision

**Arize AX Free for the deployed service, Phoenix for local work.** With `ARIZE_SPACE_ID` and
`ARIZE_API_KEY` set, traces go to AX. Otherwise they go to `PHOENIX_COLLECTOR_ENDPOINT` when it is
set, and tracing is off when it is not. One key without the other stops the start. Both
destinations use `arize-phoenix-otel`, so there is no new dependency.

**Only agent runs are traced.** FastAPI makes four spans for each request once a tracer provider is
set, and Render's health checks alone would use up the monthly quota. `create_app` turns that off.

**Every span names its run.** `trace_run` puts the account, tier, `sid` and `thread_id` in each
span's `metadata`, and the `thread_id` in `session.id`. Spans of our own add to that metadata
through `span_metadata`; setting it directly would replace it. They start with `start_span`, which places
them under the graph node that runs them, so one message is one trace.

**Traces keep the message text.** Without it, a trace shows that a step ran but not why the
answer was wrong. The login screen tells visitors that messages are recorded. Passwords, API keys
and tokens never reach a span, and a test checks this.

**Shutdown sends the waiting spans.** Spans leave in batches from a background thread. Uvicorn
ends the process with the signal it received, which skips Python's exit hooks, so the app's
shutdown sends them itself.

## Consequences

- A second company, besides the model provider, receives what visitors type. PII redaction (M9.2)
  must cover traces too.
- When AX is down or the monthly quota is used up, traces are lost and replies are not affected.
- A trace older than 15 days is gone, so evidence for a bug report must be copied out earlier.
- The endpoint is AX's US one. An EU space needs a code change.
