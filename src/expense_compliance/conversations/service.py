"""Conversation logic on top of the graph's checkpoints: state, titles and thread lists.

No FastAPI here: routes turn a missing conversation into a 404.
"""

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import StateSnapshot

from expense_compliance.orchestration.supervisor import App

TITLE_LENGTH = 60


def thread_config(thread_id: str) -> Any:
    return {"configurable": {"thread_id": thread_id}}


def checkpointer(graph: App) -> BaseCheckpointSaver[Any]:
    saver = graph.checkpointer
    if not isinstance(saver, BaseCheckpointSaver):
        raise TypeError("The app needs a checkpointer.")
    return saver


async def find_state(graph: App, thread_id: str) -> StateSnapshot | None:
    """The conversation's state, or None when the thread has no messages."""
    state = await graph.aget_state(thread_config(thread_id))
    return state if state.values else None


async def is_pending(graph: App, thread_id: str) -> bool:
    """True when a deletion in this conversation waits for approval."""
    return bool((await graph.aget_state(thread_config(thread_id))).interrupts)


def title_for(values: dict[str, Any], chosen: str | None) -> str:
    """The title the user chose, otherwise the first message, cut to `TITLE_LENGTH`."""
    if chosen:
        return chosen
    first = next((m.text for m in values.get("messages", []) if isinstance(m, HumanMessage)), "")
    first = " ".join(first.split())
    return first if len(first) <= TITLE_LENGTH else first[: TITLE_LENGTH - 1].rstrip() + "…"


async def list_threads(graph: App, titles: dict[str, str]) -> list[dict[str, Any]]:
    """Conversations, most recently updated first."""
    updated: dict[str, str] = {}
    async for saved in checkpointer(graph).alist(None):
        thread_id = saved.config["configurable"]["thread_id"]
        updated[thread_id] = max(updated.get(thread_id, ""), saved.checkpoint["ts"])
    out = []
    for thread_id, ts in sorted(updated.items(), key=lambda kv: kv[1], reverse=True):
        state = await find_state(graph, thread_id)
        if state is None:
            continue
        out.append(
            {
                "thread_id": thread_id,
                "title": title_for(state.values, titles.get(thread_id)),
                "updated_at": ts,
            }
        )
    return out


def transcript(state: StateSnapshot) -> list[dict[str, str]]:
    """The user's messages and the assistant's text replies, in order."""
    return [
        {"role": "user" if isinstance(m, HumanMessage) else "assistant", "text": m.text}
        for m in state.values["messages"]
        if isinstance(m, HumanMessage) or (isinstance(m, AIMessage) and m.text)
    ]
