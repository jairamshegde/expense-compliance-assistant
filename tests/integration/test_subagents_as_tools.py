"""The subagents-as-tools supervisor and its path eval, with a fake model."""

from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.db.employees import get_employee
from expense_compliance.db.expenses import JsonExpenseRepository
from expense_compliance.orchestration.supervisor import NOT_AVAILABLE
from experiments.subagents_as_tools.eval import FAKE_RESULTS, first_call, run_path
from experiments.subagents_as_tools.graph import build_app
from tests.integration.fakes import FakeToolModel


def call(name: str, request: str, call_id: str = "c1") -> dict[str, Any]:
    return {"name": name, "args": {"request": request}, "id": call_id}


def fake(*replies: AIMessage) -> FakeToolModel:
    return FakeToolModel(messages=iter(replies))


def run(tmp_path: Path, *replies: AIMessage) -> dict[str, Any]:
    app = build_app(fake(*replies), InMemorySaver())
    context = AgentContext(
        employee=get_employee("E1001"), repo=JsonExpenseRepository(tmp_path / "e.json")
    )
    return app.invoke(
        {"messages": [HumanMessage("Add 18 for lunch")]},
        {"configurable": {"thread_id": "t1"}},
        context=context,
    )


def test_expense_agent_reply_comes_back_as_the_tool_result(tmp_path: Path) -> None:
    out = run(
        tmp_path,
        AIMessage("", tool_calls=[call("expense_agent", "Add 18 for lunch")]),
        AIMessage("Recorded 18 for lunch in Chicago."),  # the expense agent
        AIMessage("Done: 18 for lunch, recorded in Chicago."),  # the supervisor
    )

    [result] = [m for m in out["messages"] if isinstance(m, ToolMessage)]
    assert result.text == "Recorded 18 for lunch in Chicago."
    assert result.tool_call_id == "c1"
    assert out["messages"][-1].text == "Done: 18 for lunch, recorded in Chicago."


def test_unbuilt_specialist_returns_the_not_available_text(tmp_path: Path) -> None:
    out = run(
        tmp_path,
        AIMessage("", tool_calls=[call("policy_agent", "Is wine allowed?")]),
        AIMessage("Policy questions aren't available yet."),
    )

    [result] = [m for m in out["messages"] if isinstance(m, ToolMessage)]
    assert result.text == NOT_AVAILABLE["policy_agent"]


def test_first_call_reads_only_the_first_reply() -> None:
    model = fake(AIMessage("", tool_calls=[call("expense_agent", "Add 18")]))

    agents, reply = first_call(model, {"message": "Add 18"})

    assert agents == ["expense_agent"]
    assert reply == ""


def test_path_feeds_fake_results_until_the_supervisor_replies() -> None:
    model = fake(
        AIMessage("", tool_calls=[call("expense_agent", "Add 30 for lunch")]),
        AIMessage("", tool_calls=[call("policy_agent", "Is wine allowed?", "c2")]),
        AIMessage("Added, and wine is fine."),
    )

    agents, reply = run_path(model, {"message": "Add 30 for lunch and is wine ok?"}, 4)

    assert agents == ["expense_agent", "policy_agent"]
    assert reply == "Added, and wine is fine."
    assert "policy_agent" in FAKE_RESULTS


def test_path_that_hits_the_step_limit_has_no_reply() -> None:
    looping = [AIMessage("", tool_calls=[call("expense_agent", "x", f"c{i}")]) for i in range(3)]

    agents, reply = run_path(fake(*looping), {"message": "x"}, 3)

    assert agents == ["expense_agent"]
    assert reply == ""
