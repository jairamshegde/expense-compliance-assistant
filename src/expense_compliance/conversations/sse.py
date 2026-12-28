"""Runs the graph and sends its events as Server-Sent Events. See `events.py` for the types."""

import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import aclosing
from typing import Any

import anyio
from fastapi.responses import StreamingResponse
from langgraph.errors import GraphRecursionError
from openai import APIConnectionError, InternalServerError, RateLimitError

from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.auth.models import CurrentUser
from expense_compliance.conversations.events import astream_events
from expense_compliance.conversations.service import close_broken_run, thread_config
from expense_compliance.core.observability import trace_run
from expense_compliance.limits.checks import LimitHit
from expense_compliance.limits.counter import UsageCounter
from expense_compliance.orchestration.supervisor import App

logger = logging.getLogger(__name__)

ERROR_MESSAGE = "Something went wrong. Please try again."
UNAVAILABLE_MESSAGE = "The AI service isn't responding. Please try again in a minute."
STEP_LIMIT_MESSAGE = "This request needed too many steps. Try asking for one thing at a time."


def stream_response(
    graph: App,
    run_input: Any,
    thread_id: str,
    context: AgentContext,
    user: CurrentUser,
    *,
    step_limit: int | None = None,
    on_done: Callable[[int, int], Awaitable[None]] | None = None,
) -> StreamingResponse:
    """A failed run ends with `error`, then `done`. When the client disconnects, the server
    stops reading the stream, which cancels the run. Either way, expenses the run had already
    changed stay changed, and the conversation says so.

    `on_done` gets the run's input and output tokens when the run ends, also when it failed or
    was stopped, so a broken run still counts.
    """

    async def body() -> AsyncIterator[str]:
        counter = UsageCounter()
        ended = False
        config = thread_config(thread_id, step_limit) | {"callbacks": [counter]}
        try:
            with trace_run(thread_id, account=user.username, tier=user.tier, sid=user.sid):
                try:
                    async with aclosing(
                        astream_events(graph, run_input, config, context)
                    ) as stream:
                        async for name, payload in stream:
                            yield _sse(name, payload)
                    ended = True
                except Exception as exc:
                    logger.exception("Run failed on thread %s", thread_id)
                    message = await _close(graph, thread_id) or _reason(exc)
                    ended = True
                    yield _sse("error", {"message": message})
            yield _sse("done", {})
        finally:
            # Shielded: a client that disconnects cancels the stream, and the changes and the
            # usage of a stopped run must still be recorded.
            with anyio.CancelScope(shield=True):
                if not ended:
                    await _close(graph, thread_id)
                if on_done is not None:
                    try:
                        await on_done(counter.input_tokens, counter.output_tokens)
                    except Exception:
                        logger.exception("Could not record usage on thread %s", thread_id)

    headers = {"X-Thread-Id": thread_id, "Cache-Control": "no-cache"}
    return StreamingResponse(body(), media_type="text/event-stream", headers=headers)


async def _close(graph: App, thread_id: str) -> str | None:
    try:
        return await close_broken_run(graph, thread_id)
    except Exception:
        logger.exception("Could not close the broken run on thread %s", thread_id)
        return None


def _reason(exc: Exception) -> str:
    if isinstance(exc, GraphRecursionError):
        return STEP_LIMIT_MESSAGE
    # Timeouts are connection errors. The client has already retried all of these.
    if isinstance(exc, APIConnectionError | RateLimitError | InternalServerError):
        return UNAVAILABLE_MESSAGE
    return ERROR_MESSAGE


def limit_response(hit: LimitHit) -> StreamingResponse:
    """A refused turn: `limit`, then `done`. Nothing runs and no thread is made."""

    async def body() -> AsyncIterator[str]:
        yield _sse("limit", {"which": hit.which, "message": hit.message})
        yield _sse("done", {})

    return StreamingResponse(
        body(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
    )


def _sse(name: str, payload: dict[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps(payload)}\n\n"
