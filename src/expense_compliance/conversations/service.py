"""Conversation logic on top of the graph's checkpoints: state, titles and transcripts.

No FastAPI here: routes turn a missing conversation into a 404.
"""

import json
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import StateSnapshot

from expense_compliance.agents.expense.tools import add_expense, delete_expenses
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


async def close_broken_run(graph: App, thread_id: str) -> str | None:
    """Tells the conversation what a failed or stopped run had already changed.

    The agent's messages reach the conversation only when the agent finishes. Without this, the
    next turn would not know about a saved expense, and the user could add it twice. An approval
    that was already answered would also still look pending.

    Returns the text it wrote, or None when there was nothing to tell.
    """
    config = thread_config(thread_id)
    state = await graph.aget_state(config, subgraphs=True)
    if not state.next:
        return None  # The run finished.
    messages = state.values.get("messages", [])
    for task in state.tasks:
        if isinstance(task.state, StateSnapshot):
            messages = task.state.values.get("messages", messages)
    if state.interrupts and isinstance(messages[-1], AIMessage):
        return None  # The approval still waits for its answer.
    changes = _changes(messages)
    if changes:
        text = (
            f"{changes} I couldn't finish the reply, but this is done. "
            "You don't need to ask for it again."
        )
    elif state.interrupts:
        text = "I couldn't finish the reply. No expenses were changed."
    else:
        return None
    # `dispatch` has no fixed next node, so this also ends the broken run.
    await graph.aupdate_state(config, {"messages": [AIMessage(text)]}, as_node="dispatch")
    return text


def _changes(messages: list[Any]) -> str:
    """The expenses saved and deleted since the user's last message, or ""."""
    saved: list[dict[str, Any]] = []
    deleted: list[dict[str, Any]] = []
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            break
        if not isinstance(message, ToolMessage):
            continue
        try:
            result = json.loads(message.text)
        except json.JSONDecodeError:
            continue  # A rejected delete is plain text.
        if message.name == add_expense.name and "added" in result:
            saved.insert(0, result["added"])
        elif message.name == delete_expenses.name:
            deleted = result.get("deleted", []) + deleted
    parts = [("Saved", saved), ("Deleted", deleted)]
    return " ".join(
        f"{verb}: {'; '.join(f'${e["amount"]:.2f} for {e["description"]}' for e in expenses)}."
        for verb, expenses in parts
        if expenses
    )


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
