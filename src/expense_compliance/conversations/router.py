"""Conversation routes: send a message, answer an approval, and manage threads."""

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import StreamingResponse
from langchain_core.messages import HumanMessage
from langgraph.types import Command, StateSnapshot

from expense_compliance.agents.expense.state import ApprovalDecision
from expense_compliance.api.deps import ContextDep, GraphDep, TitlesDep
from expense_compliance.conversations.schemas import ChatRequest, RenameRequest, ResumeRequest
from expense_compliance.conversations.service import (
    checkpointer,
    find_state,
    is_pending,
    list_threads,
    title_for,
    transcript,
)
from expense_compliance.conversations.sse import stream_response
from expense_compliance.orchestration.supervisor import App

router = APIRouter(tags=["conversations"])


@router.post("/chat")
async def chat(request: ChatRequest, graph: GraphDep, context: ContextDep) -> StreamingResponse:
    thread_id = request.thread_id or str(uuid.uuid4())
    if request.thread_id and await is_pending(graph, thread_id):
        raise HTTPException(409, "Approve or reject the pending deletion first.")
    run_input = {"messages": [HumanMessage(request.message)]}
    return stream_response(graph, run_input, thread_id, context)


@router.post("/resume")
async def resume(request: ResumeRequest, graph: GraphDep, context: ContextDep) -> StreamingResponse:
    if not await is_pending(graph, request.thread_id):
        raise HTTPException(409, "Nothing in this conversation is waiting for approval.")
    decision = ApprovalDecision(decision=request.decision, reason=request.reason)
    run_input: Command[Any] = Command(resume=decision.model_dump())
    return stream_response(graph, run_input, request.thread_id, context)


@router.get("/threads")
async def threads(graph: GraphDep, titles: TitlesDep) -> list[dict[str, Any]]:
    """Conversations, most recently updated first."""
    return await list_threads(graph, titles)


@router.patch("/threads/{thread_id}")
async def rename(
    thread_id: str, request: RenameRequest, graph: GraphDep, titles: TitlesDep
) -> dict[str, str]:
    title = " ".join(request.title.split())
    if not title:
        raise HTTPException(422, "The title can't be blank.")
    await _existing(graph, thread_id)
    titles[thread_id] = title
    return {"thread_id": thread_id, "title": title}


@router.delete("/threads/{thread_id}", status_code=204)
async def delete(thread_id: str, graph: GraphDep, titles: TitlesDep) -> Response:
    """Deletes the conversation only. Expenses it added or deleted stay as they are."""
    await _existing(graph, thread_id)
    await checkpointer(graph).adelete_thread(thread_id)
    titles.pop(thread_id, None)
    return Response(status_code=204)


@router.get("/threads/{thread_id}")
async def thread(thread_id: str, graph: GraphDep, titles: TitlesDep) -> dict[str, Any]:
    """The conversation so far and any pending approval, for a client that reloads."""
    state = await _existing(graph, thread_id)
    return {
        "thread_id": thread_id,
        "title": title_for(state.values, titles.get(thread_id)),
        "messages": transcript(state),
        "citations": state.values.get("citations", []),
        "interrupt": state.interrupts[0].value if state.interrupts else None,
    }


async def _existing(graph: App, thread_id: str) -> StateSnapshot:
    state = await find_state(graph, thread_id)
    if state is None:
        raise HTTPException(404, "Conversation not found.")
    return state
