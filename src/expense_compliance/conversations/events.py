"""The app's stream as client events. The web API sends them as Server-Sent Events; the
terminal client prints them.

| Event | Payload |
|---|---|
| route | agents: the agents chosen for this message |
| tool_call | id, name, args |
| tool_result | id, name, content: the parsed JSON result, or text |
| token | id, text. Tokens with the same id belong to one reply |
| citations | citations: section_id, title and text of each cited section |
| interrupt | deletes: the expenses waiting for approval |

The API adds `error`, `limit` (which: turns or daily_tokens, and message; the turn did not
run) and `done`. A reply that is not streamed, such as a policy answer, comes
as one token with the whole text.
"""

import json
import uuid
from collections.abc import AsyncGenerator, Iterator
from contextlib import aclosing
from typing import Any, cast

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langgraph.types import StreamMode

from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.orchestration.supervisor import App

Event = tuple[str, dict[str, Any]]
STREAM_MODES: list[StreamMode] = ["updates", "messages"]


def to_events(item: Any) -> list[Event]:
    """Events for one item of `stream(..., stream_mode=STREAM_MODES, subgraphs=True)`."""
    namespace, mode, data = cast(tuple[Any, str, Any], item)
    if mode == "messages":
        chunk, metadata = data
        if metadata.get("langgraph_node") == "assistant" and chunk.text:
            return [("token", {"id": chunk.id, "text": chunk.text})]
        return []
    events: list[Event] = []
    for node, update in data.items():
        if node == "__interrupt__":
            # The pause is reported by the subgraph and again by the top graph: send it once.
            if not namespace:
                events.append(("interrupt", update[0].value))
        elif not update:
            continue
        elif node == "supervisor":
            if update.get("queue"):
                events.append(("route", {"agents": update["queue"]}))
            events += _whole_replies(update)
        elif node in ("dispatch", "policy_agent"):
            events += _whole_replies(update)
        elif node == "assistant":
            last = update["messages"][-1]
            if isinstance(last, AIMessage):
                for call in last.tool_calls:
                    payload = {"id": call["id"], "name": call["name"], "args": call["args"]}
                    events.append(("tool_call", payload))
        elif node == "tools":
            for message in update["messages"]:
                events.append(("tool_result", _tool_result(message)))
        if node in ("policy_agent", "expense_agent") and update.get("citations"):
            events.append(("citations", {"citations": update["citations"]}))
    return events


def stream_events(app: App, run_input: Any, config: Any, context: AgentContext) -> Iterator[Event]:
    for item in app.stream(
        run_input, config, context=context, stream_mode=STREAM_MODES, subgraphs=True
    ):
        yield from to_events(item)


async def astream_events(
    app: App, run_input: Any, config: Any, context: AgentContext
) -> AsyncGenerator[Event]:
    """Close it to stop the run: the run has then ended and its last step is stored."""
    run = app.astream(run_input, config, context=context, stream_mode=STREAM_MODES, subgraphs=True)
    async with aclosing(cast(AsyncGenerator[Any], run)) as items:
        async for item in items:
            for event in to_events(item):
                yield event


def _whole_replies(update: dict[str, Any]) -> list[Event]:
    return [
        ("token", {"id": m.id or str(uuid.uuid4()), "text": m.text})
        for m in update.get("messages", [])
        if isinstance(m, AIMessage) and m.text
    ]


def _tool_result(message: BaseMessage) -> dict[str, Any]:
    tool_call_id = message.tool_call_id if isinstance(message, ToolMessage) else None
    try:
        content: Any = json.loads(message.text)
    except json.JSONDecodeError:
        content = message.text
    return {"id": tool_call_id, "name": message.name, "content": content}
