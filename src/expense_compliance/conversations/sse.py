"""Runs the graph and sends its events as Server-Sent Events. See `events.py` for the types."""

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi.responses import StreamingResponse
from openinference.instrumentation import using_session

from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.conversations.events import astream_events
from expense_compliance.conversations.service import thread_config
from expense_compliance.orchestration.supervisor import App

logger = logging.getLogger(__name__)

ERROR_MESSAGE = "Something went wrong. Please try again."


def stream_response(
    graph: App,
    run_input: Any,
    thread_id: str,
    context: AgentContext,
    *,
    step_limit: int | None = None,
) -> StreamingResponse:
    """A failed run ends with `error`, then `done`. When the client disconnects, the server
    stops reading the stream, which cancels the run."""

    async def body() -> AsyncIterator[str]:
        # Groups a conversation's traces in Phoenix. Does nothing when tracing is off.
        with using_session(thread_id):
            try:
                async for name, payload in astream_events(
                    graph, run_input, thread_config(thread_id, step_limit), context
                ):
                    yield _sse(name, payload)
            except Exception:
                logger.exception("Run failed on thread %s", thread_id)
                yield _sse("error", {"message": ERROR_MESSAGE})
        yield _sse("done", {})

    headers = {"X-Thread-Id": thread_id, "Cache-Control": "no-cache"}
    return StreamingResponse(body(), media_type="text/event-stream", headers=headers)


def _sse(name: str, payload: dict[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps(payload)}\n\n"
