"""Conversation routes: send a message, answer an approval, and manage threads."""

import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from langchain_core.messages import HumanMessage
from langgraph.types import Command, StateSnapshot

from expense_compliance.agents.expense.state import ApprovalDecision
from expense_compliance.api.deps import (
    ContextDep,
    GraphDep,
    OwnerDep,
    ProviderDep,
    RunningDep,
    ThreadsDep,
    UsageDep,
)
from expense_compliance.auth.dependencies import CurrentUserDep, current_user
from expense_compliance.auth.models import CurrentUser
from expense_compliance.conversations.schemas import ChatRequest, RenameRequest, ResumeRequest
from expense_compliance.conversations.service import (
    checkpointer,
    find_state,
    is_pending,
    title_from,
    transcript,
)
from expense_compliance.conversations.sse import limit_response, stream_response
from expense_compliance.conversations.store import Owner, Thread, ThreadStore
from expense_compliance.core.config import TIER_LIMITS, graph_key
from expense_compliance.limits.cap import check_message
from expense_compliance.limits.checks import ceiling_limit, today, turn_limit
from expense_compliance.limits.running import RunningSessions
from expense_compliance.limits.store import UsageStore
from expense_compliance.orchestration.supervisor import App

# Every route needs a login, including those that never build the agent context.
router = APIRouter(tags=["conversations"], dependencies=[Depends(current_user)])

NO_FALLBACK = (
    "This conversation used the fallback model, which is no longer configured. "
    "Start a new conversation."
)


@router.post("/chat")
async def chat(
    request: ChatRequest,
    http: Request,
    graph: GraphDep,
    provider: ProviderDep,
    context: ContextDep,
    threads: ThreadsDep,
    owner: OwnerDep,
    user: CurrentUserDep,
    usage: UsageDep,
    running: RunningDep,
) -> StreamingResponse:
    check_message(request.message)
    thread_id = request.thread_id or str(uuid.uuid4())
    if request.thread_id:
        # An existing conversation stays on the model it started with.
        graph = _run_graph(http, user, await _owned(threads, owner, thread_id))
    if request.thread_id and await is_pending(graph, thread_id):
        raise HTTPException(409, "Approve or reject the pending deletion first.")
    if hit := await turn_limit(user, usage, today()):
        return limit_response(hit)
    _start(running, user)
    try:
        await threads.touch(owner, thread_id, title_from(request.message), provider)
    except BaseException:
        running.finish(user.sid)
        raise
    run_input = {"messages": [HumanMessage(request.message)]}
    return stream_response(
        graph,
        run_input,
        thread_id,
        context,
        user,
        step_limit=TIER_LIMITS[user.tier].step_limit,
        on_done=_recorder(usage, user, running, turns=1),
    )


@router.post("/resume")
async def resume(
    request: ResumeRequest,
    http: Request,
    context: ContextDep,
    threads: ThreadsDep,
    owner: OwnerDep,
    user: CurrentUserDep,
    usage: UsageDep,
    running: RunningDep,
) -> StreamingResponse:
    check_message(request.reason)
    graph = _run_graph(http, user, await _owned(threads, owner, request.thread_id))
    if not await is_pending(graph, request.thread_id):
        raise HTTPException(409, "Nothing in this conversation is waiting for approval.")
    if hit := await ceiling_limit(user, usage, today()):
        return limit_response(hit)
    _start(running, user)
    try:
        await threads.touch(owner, request.thread_id)
    except BaseException:
        running.finish(user.sid)
        raise
    decision = ApprovalDecision(decision=request.decision, reason=request.reason)
    run_input: Command[Any] = Command(resume=decision.model_dump())
    return stream_response(
        graph,
        run_input,
        request.thread_id,
        context,
        user,
        step_limit=TIER_LIMITS[user.tier].step_limit,
        on_done=_recorder(usage, user, running, turns=0),
    )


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
    await _owned(threads, owner, thread_id)
    await _existing(graph, thread_id)
    await threads.rename(owner, thread_id, title)
    return {"thread_id": thread_id, "title": title}


@router.delete("/threads/{thread_id}", status_code=204)
async def delete(thread_id: str, graph: GraphDep, threads: ThreadsDep, owner: OwnerDep) -> Response:
    """Deletes the conversation only. Expenses it added or deleted stay as they are.

    A listed thread may have no messages, when its first run never saved one. It can still go.
    """
    await _owned(threads, owner, thread_id)
    if await find_state(graph, thread_id):
        await checkpointer(graph).adelete_thread(thread_id)
    await threads.delete(owner, thread_id)
    return Response(status_code=204)


@router.get("/threads/{thread_id}")
async def thread(
    thread_id: str, graph: GraphDep, threads: ThreadsDep, owner: OwnerDep
) -> dict[str, Any]:
    """The conversation so far and any pending approval, for a client that reloads."""
    saved = await _owned(threads, owner, thread_id)
    state = await _existing(graph, thread_id)
    return {
        "thread_id": thread_id,
        "title": saved.title,
        "messages": transcript(state),
        "citations": state.values.get("citations", []),
        "interrupt": state.interrupts[0].value if state.interrupts else None,
    }


def _start(running: RunningSessions, user: CurrentUser) -> None:
    if not running.start(user.sid):
        raise HTTPException(409, "Wait for the current reply to finish.")


def _recorder(
    usage: UsageStore, user: CurrentUser, running: RunningSessions, turns: int
) -> Callable[[int, int], Awaitable[None]]:
    """Records a run's tokens and frees the session for its next run.

    A chat message also counts as one turn, a resume does not.
    """

    async def record(input_tokens: int, output_tokens: int) -> None:
        try:
            await usage.record(user.sid, user.user_id, today(), turns, input_tokens, output_tokens)
        finally:
            running.finish(user.sid)

    return record


async def _owned(threads: ThreadStore, owner: Owner, thread_id: str) -> Thread:
    """The owner's thread. Another owner's thread is 404 too, so its id is not confirmed."""
    thread = await threads.get(owner, thread_id)
    if thread is None:
        raise HTTPException(404, "Conversation not found.")
    return thread


def _run_graph(http: Request, user: CurrentUser, thread: Thread) -> App:
    """The graph that runs an existing conversation: the one it started on. Rename, delete and
    load only read checkpoints, which every graph shares, so they use any graph."""
    graph: App | None = http.app.state.graphs.get(graph_key(user.tier, thread.provider))
    if graph is None:
        raise HTTPException(409, NO_FALLBACK)
    return graph


async def _existing(graph: App, thread_id: str) -> StateSnapshot:
    state = await find_state(graph, thread_id)
    if state is None:
        raise HTTPException(404, "Conversation not found.")
    return state
