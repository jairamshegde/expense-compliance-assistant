"""Web API. Replies stream as Server-Sent Events; see `events.py` for the event types.

    uvicorn expense_compliance.api.app:create_app --factory

Until authentication (roadmap M3.4), every request acts for the configured employee, and
conversations and their titles live in memory, so a restart loses them. When `web/dist` exists,
the built web client is served at `/`.
"""

import json
import logging
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command, StateSnapshot
from openinference.instrumentation import using_session
from pydantic import BaseModel, ConfigDict, Field

from expense_compliance.agents.expense.state import AgentContext, ApprovalDecision
from expense_compliance.api.events import astream_events
from expense_compliance.core.config import ROOT, get_settings
from expense_compliance.core.observability import setup_tracing
from expense_compliance.orchestration.supervisor import App
from expense_compliance.wiring import build_from_settings, seed_if_missing

logger = logging.getLogger(__name__)

ERROR_MESSAGE = "Something went wrong. Please try again."
WEB_DIST = ROOT / "web" / "dist"
TITLE_LENGTH = 60


class ChatRequest(BaseModel):
    # The example starts a conversation: an example thread_id would join every try to one.
    model_config = ConfigDict(json_schema_extra={"examples": [{"message": "Add 4 for coffee"}]})

    thread_id: str | None = None  # Leave empty to start a conversation.
    message: str = Field(min_length=1)


class RenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=100)


class ResumeRequest(ApprovalDecision):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"thread_id": "from X-Thread-Id", "decision": "approve"}]}
    )

    thread_id: str


def create_app(
    graph: App | None = None,
    context: AgentContext | None = None,
    model: str | None = None,
    web_dist: Path = WEB_DIST,
) -> FastAPI:
    """The web app. Tests pass a graph and context; otherwise they are built from settings."""
    if graph is None or context is None:
        settings = get_settings()
        setup_tracing(settings)
        seed_if_missing(settings.expenses_file)
        graph, context = build_from_settings(settings, InMemorySaver())
        model = settings.model
    app_graph, run_context = graph, context
    titles: dict[str, str] = {}  # Titles the user chose. Others come from the first message.
    api = FastAPI(title="Halden & Co expense assistant")

    @api.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @api.post("/chat")
    async def chat(request: ChatRequest) -> StreamingResponse:
        thread_id = request.thread_id or str(uuid.uuid4())
        if request.thread_id and await _pending(app_graph, thread_id):
            raise HTTPException(409, "Approve or reject the pending deletion first.")
        run_input = {"messages": [HumanMessage(request.message)]}
        return _stream(app_graph, run_input, thread_id, run_context)

    @api.post("/resume")
    async def resume(request: ResumeRequest) -> StreamingResponse:
        if not await _pending(app_graph, request.thread_id):
            raise HTTPException(409, "Nothing in this conversation is waiting for approval.")
        decision = ApprovalDecision(decision=request.decision, reason=request.reason)
        run_input: Command[Any] = Command(resume=decision.model_dump())
        return _stream(app_graph, run_input, request.thread_id, run_context)

    @api.get("/me")
    async def me() -> dict[str, Any]:
        employee = run_context.employee
        return {
            "employee_id": employee.employee_id,
            "name": employee.name,
            "title": employee.title,
            "model": model,
        }

    @api.get("/threads")
    async def threads() -> list[dict[str, Any]]:
        """Conversations, most recently updated first."""
        updated: dict[str, str] = {}
        async for saved in _checkpointer(app_graph).alist(None):
            thread_id = saved.config["configurable"]["thread_id"]
            updated[thread_id] = max(updated.get(thread_id, ""), saved.checkpoint["ts"])
        out = []
        for thread_id, ts in sorted(updated.items(), key=lambda kv: kv[1], reverse=True):
            state = await app_graph.aget_state(_config(thread_id))
            if not state.values:
                continue
            out.append(
                {
                    "thread_id": thread_id,
                    "title": _title(state.values, titles.get(thread_id)),
                    "updated_at": ts,
                }
            )
        return out

    @api.patch("/threads/{thread_id}")
    async def rename(thread_id: str, request: RenameRequest) -> dict[str, str]:
        title = " ".join(request.title.split())
        if not title:
            raise HTTPException(422, "The title can't be blank.")
        await _existing(app_graph, thread_id)
        titles[thread_id] = title
        return {"thread_id": thread_id, "title": title}

    @api.delete("/threads/{thread_id}", status_code=204)
    async def delete(thread_id: str) -> Response:
        """Deletes the conversation only. Expenses it added or deleted stay as they are."""
        await _existing(app_graph, thread_id)
        await _checkpointer(app_graph).adelete_thread(thread_id)
        titles.pop(thread_id, None)
        return Response(status_code=204)

    @api.get("/threads/{thread_id}")
    async def thread(thread_id: str) -> dict[str, Any]:
        """The conversation so far and any pending approval, for a client that reloads."""
        state = await _existing(app_graph, thread_id)
        messages = [
            {"role": "user" if isinstance(m, HumanMessage) else "assistant", "text": m.text}
            for m in state.values["messages"]
            if isinstance(m, HumanMessage) or (isinstance(m, AIMessage) and m.text)
        ]
        return {
            "thread_id": thread_id,
            "title": _title(state.values, titles.get(thread_id)),
            "messages": messages,
            "citations": state.values.get("citations", []),
            "interrupt": state.interrupts[0].value if state.interrupts else None,
        }

    if web_dist.is_dir():
        # After the API routes, so they take precedence.
        api.mount("/", StaticFiles(directory=web_dist, html=True), name="web")
    return api


def _checkpointer(graph: App) -> BaseCheckpointSaver[Any]:
    checkpointer = graph.checkpointer
    if not isinstance(checkpointer, BaseCheckpointSaver):
        raise TypeError("The app needs a checkpointer.")
    return checkpointer


async def _existing(graph: App, thread_id: str) -> StateSnapshot:
    state = await graph.aget_state(_config(thread_id))
    if not state.values:
        raise HTTPException(404, "Conversation not found.")
    return state


def _title(values: dict[str, Any], chosen: str | None) -> str:
    if chosen:
        return chosen
    first = next((m.text for m in values.get("messages", []) if isinstance(m, HumanMessage)), "")
    first = " ".join(first.split())
    return first if len(first) <= TITLE_LENGTH else first[: TITLE_LENGTH - 1].rstrip() + "…"


def _config(thread_id: str) -> Any:
    return {"configurable": {"thread_id": thread_id}}


async def _pending(graph: App, thread_id: str) -> bool:
    return bool((await graph.aget_state(_config(thread_id))).interrupts)


def _stream(graph: App, run_input: Any, thread_id: str, context: AgentContext) -> StreamingResponse:
    """Runs the graph and sends its events. A failed run ends with `error`, then `done`. When
    the client disconnects, the server stops reading the stream, which cancels the run."""

    async def body() -> AsyncIterator[str]:
        # Groups a conversation's traces in Phoenix. Does nothing when tracing is off.
        with using_session(thread_id):
            try:
                async for name, payload in astream_events(
                    graph, run_input, _config(thread_id), context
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
