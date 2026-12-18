"""Conversation logic on top of the graph's checkpoints: state, titles and transcripts.

No FastAPI here: routes turn a missing conversation into a 404.
"""

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import StateSnapshot

from expense_compliance.orchestration.supervisor import App

TITLE_LENGTH = 60


def thread_config(thread_id: str, step_limit: int | None = None) -> Any:
    """The run config. `step_limit` caps the graph steps of one run."""
    config: dict[str, Any] = {"configurable": {"thread_id": thread_id}}
    if step_limit is not None:
        config["recursion_limit"] = step_limit
    return config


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


def title_from(text: str) -> str:
    """A thread title from a message: whitespace collapsed, cut to `TITLE_LENGTH`."""
    text = " ".join(text.split())
    return text if len(text) <= TITLE_LENGTH else text[: TITLE_LENGTH - 1].rstrip() + "…"


def first_message(values: dict[str, Any]) -> str:
    """The user's first message in the conversation, or "" when there is none."""
    return next((m.text for m in values.get("messages", []) if isinstance(m, HumanMessage)), "")


def transcript(state: StateSnapshot) -> list[dict[str, str]]:
    """The user's messages and the assistant's text replies, in order."""
    return [
        {"role": "user" if isinstance(m, HumanMessage) else "assistant", "text": m.text}
        for m in state.values["messages"]
        if isinstance(m, HumanMessage) or (isinstance(m, AIMessage) and m.text)
    ]
