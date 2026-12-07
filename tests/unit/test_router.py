from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableLambda

from expense_compliance.orchestration.router import (
    ROUTING_RULES,
    Route,
    conversation_view,
    decide,
)


def test_view_of_a_first_message() -> None:
    view = conversation_view([HumanMessage("Add 18 for lunch")], None)

    assert view == (
        "Conversation so far:\n(nothing yet)\n\n"
        "The assistant's last reply was written by: nobody yet\n\n"
        "Latest user message:\nAdd 18 for lunch"
    )


def test_view_skips_tool_traffic_and_names_the_last_agent() -> None:
    call = {"name": "add_expense", "args": {}, "id": "c1"}
    messages = [
        HumanMessage("Add 95 for client dinner"),
        AIMessage("", tool_calls=[call]),
        ToolMessage("{}", tool_call_id="c1"),
        AIMessage("Did you have a receipt?"),
        HumanMessage("no"),
    ]

    view = conversation_view(messages, "expense_agent")

    assert view == (
        "Conversation so far:\n"
        "User: Add 95 for client dinner\n"
        "Assistant: Did you have a receipt?\n\n"
        "The assistant's last reply was written by: expense_agent\n\n"
        "Latest user message:\nno"
    )


def test_view_keeps_only_the_last_six_lines() -> None:
    messages = [HumanMessage(f"message {i}") for i in range(10)]

    view = conversation_view(messages, None)

    assert "message 2" not in view
    assert "User: message 3" in view
    assert "User: message 8" in view


def test_decide_sends_the_rules_and_the_view() -> None:
    seen: list[Any] = []

    def router(prompt: Any) -> dict[str, Any]:
        seen.append(prompt)
        return {"agents": ["expense_agent"], "reply": ""}

    route = decide(RunnableLambda(router), [HumanMessage("hi")], "supervisor")

    assert route == Route(agents=["expense_agent"], reply="")
    [system, human] = seen[0]
    assert system.content == ROUTING_RULES
    assert "written by: supervisor" in human.content
