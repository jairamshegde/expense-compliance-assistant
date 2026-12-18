"""Conversation routes: send a message, answer an approval, and manage threads."""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import StreamingResponse
from langchain_core.messages import HumanMessage
from langgraph.types import Command, StateSnapshot

from expense_compliance.agents.expense.state import ApprovalDecision
from expense_compliance.api.deps import ContextDep, GraphDep, OwnerDep, ThreadsDep
from expense_compliance.auth.dependencies import current_user
from expense_compliance.conversations.schemas import ChatRequest, RenameRequest, ResumeRequest
from expense_compliance.conversations.service import (
    checkpointer,
    find_state,
    first_message,
    is_pending,
    title_from,
    transcript,
)
from expense_compliance.conversations.sse import stream_response
from expense_compliance.orchestration.supervisor import App

# Every route needs a login, including those that never build the agent context.
router = APIRouter(tags=["conversations"], dependencies=[Depends(current_user)])


@router.post("/chat")
async def chat(
    request: ChatRequest,
    graph: GraphDep,
    context: ContextDep,
    threads: ThreadsDep,
    owner: OwnerDep,
) -> StreamingResponse:
    thread_id = request.thread_id or str(uuid.uuid4())
    if request.thread_id and await is_pending(graph, thread_id):
        raise HTTPException(409, "Approve or reject the pending deletion first.")
    await threads.touch(owner, thread_id, title_from(request.message))
    run_input = {"messages": [HumanMessage(request.message)]}
    return stream_response(graph, run_input, thread_id, context)


@router.post("/resume")
async def resume(
    request: ResumeRequest,
    graph: GraphDep,
    context: ContextDep,
    threads: ThreadsDep,
    owner: OwnerDep,
) -> StreamingResponse:
    if not await is_pending(graph, request.thread_id):
        raise HTTPException(409, "Nothing in this conversation is waiting for approval.")
    await threads.touch(owner, request.thread_id)
    decision = ApprovalDecision(decision=request.decision, reason=request.reason)
    run_input: Command[Any] = Command(resume=decision.model_dump())
    return stream_response(graph, run_input, request.thread_id, context)


@router.get("/threads")
async def list_threads(threads: ThreadsDep, owner: OwnerDep) -> list[dict[str, str]]:
    """Conversations, most recently updated first."""
    return [
        {"thread_id": t.thread_id, "title": t.title, "updated_at": t.updated_at.isoformat()}
        for t in await threads.recent(owner)
    ]


@router.patch("/threads/{thread_id}")
async def rename(
    thread_id: str, request: RenameRequest, graph: GraphDep, threads: ThreadsDep, owner: OwnerDep
) -> dict[str, str]:
    title = " ".join(request.title.split())
    if not title:
        raise HTTPException(422, "The title can't be blank.")
    await _existing(graph, thread_id)
    await threads.rename(owner, thread_id, title)
    return {"thread_id": thread_id, "title": title}


@router.delete("/threads/{thread_id}", status_code=204)
async def delete(thread_id: str, graph: GraphDep, threads: ThreadsDep, owner: OwnerDep) -> Response:
    """Deletes the conversation only. Expenses it added or deleted stay as they are.

    A listed thread may have no messages, when its first run never saved one. It can still go.
    """
    if await find_state(graph, thread_id):
        await checkpointer(graph).adelete_thread(thread_id)
    elif not await threads.get(owner, thread_id):
        raise HTTPException(404, "Conversation not found.")
    await threads.delete(owner, thread_id)
    return Response(status_code=204)


@router.get("/threads/{thread_id}")
async def thread(
    thread_id: str, graph: GraphDep, threads: ThreadsDep, owner: OwnerDep
) -> dict[str, Any]:
    """The conversation so far and any pending approval, for a client that reloads."""
    state = await _existing(graph, thread_id)
    saved = await threads.get(owner, thread_id)
    return {
        "thread_id": thread_id,
        "title": saved.title if saved else title_from(first_message(state.values)),
        "messages": transcript(state),
        "citations": state.values.get("citations", []),
        "interrupt": state.interrupts[0].value if state.interrupts else None,
    }


async def _existing(graph: App, thread_id: str) -> StateSnapshot:
    state = await find_state(graph, thread_id)
    if state is None:
        raise HTTPException(404, "Conversation not found.")
    return state
