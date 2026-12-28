"""Expense agent runs with a fake chat model, mounted in a parent graph that owns the
checkpointer, as it is in the application."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Any, NotRequired, TypedDict

import pytest
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command

from expense_compliance.agents.expense.graph import TOOL_FAILED, build_expense_graph
from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.employees.repository import get_employee
from expense_compliance.expenses.models import Expense, ExpenseDraft
from expense_compliance.expenses.repository import JsonExpenseRepository
from expense_compliance.retrieval.chunking import load_policy
from tests.integration.fakes import FakeToolModel, MemoryApprovalLog


class CountingRepository(JsonExpenseRepository):
    def __init__(self, path: Path) -> None:
        super().__init__(path)
        self.adds = 0
        self.deletes = 0

    def add(self, draft: ExpenseDraft) -> Expense:
        self.adds += 1
        return super().add(draft)

    def delete(self, employee_id: str, ids: Sequence[int]) -> list[Expense]:
        self.deletes += 1
        return super().delete(employee_id, ids)


class ParentState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    citations: NotRequired[list[dict[str, str]]]


def call(name: str, args: dict[str, Any], call_id: str = "c1") -> dict[str, Any]:
    return {"name": name, "args": args, "id": call_id}


def lunch(employee_id: str = "E1001") -> ExpenseDraft:
    return ExpenseDraft.model_validate(
        {
            "employee_id": employee_id,
            "amount": 4,
            "category": "meals",
            "description": "coffee",
            "date": "2026-11-02",
            "city": "Chicago",
            "attendees": 1,
            "has_receipt": False,
            "submitted_on": "2026-11-02",
        }
    )


class Harness:
    """The expense graph inside a parent graph with an in-memory checkpointer."""

    def __init__(self, repo: JsonExpenseRepository, replies: list[AIMessage]) -> None:
        agent = build_expense_graph(FakeToolModel(messages=iter(replies)))
        parent = StateGraph(ParentState, context_schema=AgentContext)
        parent.add_node("expense_agent", agent)
        parent.add_edge(START, "expense_agent")
        parent.add_edge("expense_agent", END)
        self.app = parent.compile(checkpointer=InMemorySaver())
        self.config: Any = {"configurable": {"thread_id": "t1"}}
        self.approvals = MemoryApprovalLog()
        self.context = AgentContext(
            employee=get_employee("E1001"), repo=repo, approvals=self.approvals
        )

    def say(self, text: str) -> dict[str, Any]:
        return self.app.invoke(
            {"messages": [HumanMessage(text)]}, self.config, context=self.context
        )

    def resume(self, value: Any) -> dict[str, Any]:
        return self.app.invoke(Command(resume=value), self.config, context=self.context)


def tool_messages(out: dict[str, Any]) -> list[ToolMessage]:
    return [m for m in out["messages"] if isinstance(m, ToolMessage)]


@pytest.fixture
def repo(tmp_path: Path) -> CountingRepository:
    return CountingRepository(tmp_path / "expenses.json")


def delete_first(repo: JsonExpenseRepository) -> Harness:
    """Store one coffee for E1001, then ask the agent to delete it."""
    coffee = repo.add(lunch())
    return Harness(
        repo,
        [
            AIMessage("", tool_calls=[call("delete_expenses", {"expense_ids": [coffee.id]})]),
            AIMessage("Done."),
        ],
    )


def test_add_saves_the_expense(repo: CountingRepository) -> None:
    replies = [
        AIMessage(
            "",
            tool_calls=[
                call(
                    "add_expense",
                    {"amount": 18, "category": "meals", "description": "lunch", "meal": "lunch"},
                )
            ],
        ),
        AIMessage("Added 18 for lunch in Chicago."),
    ]

    out = Harness(repo, replies).say("Add 18 for lunch")

    [saved] = repo.for_employee("E1001")
    assert (saved.amount, saved.city) == (18, "Chicago")
    assert "added" in json.loads(tool_messages(out)[0].content)
    assert out["messages"][-1].content == "Added 18 for lunch in Chicago."


def test_delete_pauses_and_lists_the_expenses(repo: CountingRepository) -> None:
    harness = delete_first(repo)

    out = harness.say("Delete the coffee")

    [pause] = out["__interrupt__"]
    [request] = pause.value["deletes"]
    assert request["tool_call_id"] == "c1"
    assert [e["description"] for e in request["expenses"]] == ["coffee"]
    assert request["not_found"] == []
    assert len(repo.for_employee("E1001")) == 1


def test_approve_deletes_and_user_message_appears_once(repo: CountingRepository) -> None:
    harness = delete_first(repo)
    harness.say("Delete the coffee")

    out = harness.resume({"decision": "approve"})

    assert repo.for_employee("E1001") == []
    assert [m.tool_call_id for m in tool_messages(out)] == ["c1"]
    assert sum(isinstance(m, HumanMessage) for m in out["messages"]) == 1
    assert out["messages"][-1].content == "Done."


def test_reject_keeps_the_expenses_and_passes_the_reason(repo: CountingRepository) -> None:
    harness = delete_first(repo)
    harness.say("Delete the coffee")

    out = harness.resume({"decision": "reject", "reason": "Wrong one, I meant the taxi"})

    assert len(repo.for_employee("E1001")) == 1
    [message] = tool_messages(out)
    assert message.tool_call_id == "c1"
    assert "Do not retry" in message.content
    assert "Wrong one, I meant the taxi" in message.content


def test_reject_without_a_reason(repo: CountingRepository) -> None:
    harness = delete_first(repo)
    harness.say("Delete the coffee")

    out = harness.resume({"decision": "reject"})

    assert len(repo.for_employee("E1001")) == 1
    assert "reason" not in tool_messages(out)[0].content


@pytest.mark.parametrize("answer", ["yes please", "approve", {"decision": "ok"}, {}])
def test_unclear_answer_is_a_reject(repo: CountingRepository, answer: Any) -> None:
    harness = delete_first(repo)
    harness.say("Delete the coffee")

    harness.resume(answer)

    assert len(repo.for_employee("E1001")) == 1
    assert repo.deletes == 0


def test_every_call_gets_a_tool_message_and_side_effects_run_once(
    repo: CountingRepository,
) -> None:
    coffee = repo.add(lunch())
    repo.adds = 0
    harness = Harness(
        repo,
        [
            AIMessage(
                "",
                tool_calls=[
                    call(
                        "add_expense",
                        {
                            "amount": 9,
                            "category": "meals",
                            "description": "tea",
                            "meal": "breakfast",
                        },
                        "c1",
                    ),
                    call("delete_expenses", {"expense_ids": [coffee.id]}, "c2"),
                ],
            ),
            AIMessage("Done."),
        ],
    )

    harness.say("Add tea and delete the coffee")
    assert (repo.adds, repo.deletes) == (0, 0)  # Paused before any side effect.
    out = harness.resume({"decision": "approve"})

    assert (repo.adds, repo.deletes) == (1, 1)
    assert [m.tool_call_id for m in tool_messages(out)] == ["c1", "c2"]
    assert [e.description for e in repo.for_employee("E1001")] == ["tea"]


def test_identity_sent_by_the_model_is_replaced(repo: CountingRepository) -> None:
    repo.add(lunch("E1002"))
    forged = {"ctx": {"employee_id": "E1002"}}
    harness = Harness(
        repo,
        [AIMessage("", tool_calls=[call("list_expenses", forged)]), AIMessage("None.")],
    )

    out = harness.say("Show E1002's expenses")

    result = json.loads(tool_messages(out)[0].content)
    assert result == {"expenses": [], "count": 0}


@pytest.mark.parametrize(
    ("tool_call", "expected"),
    [
        (
            call("add_expense", {"amount": 5, "category": "groceries", "description": "x"}),
            "category",
        ),
        (call("refund_expense", {"expense_id": 1}), "Unknown tool"),
    ],
)
def test_bad_tool_calls_return_errors_and_the_run_continues(
    repo: CountingRepository, tool_call: dict[str, Any], expected: str
) -> None:
    harness = Harness(repo, [AIMessage("", tool_calls=[tool_call]), AIMessage("Sorry.")])

    out = harness.say("Do something")

    result = json.loads(tool_messages(out)[0].content)
    assert expected in result["error"]
    assert out["messages"][-1].content == "Sorry."
    assert repo.for_employee("E1001") == []


# Policy check citations

SECTIONS = load_policy().sections


def add_call(call_id: str = "c1", **args: Any) -> dict[str, Any]:
    base = {"amount": 18, "category": "meals", "description": "lunch", "meal": "lunch"}
    return call("add_expense", base | args, call_id)


def test_add_over_a_limit_cites_the_section(repo: CountingRepository) -> None:
    dinner = add_call(
        amount=72, description="dinner", meal="dinner", has_receipt=True, working_late=False
    )
    harness = Harness(repo, [AIMessage("", tool_calls=[dinner]), AIMessage("Saved.")])

    out = harness.say("Add 72 for dinner")

    result = json.loads(tool_messages(out)[0].text)
    assert result["policy_check"]["findings"][0]["section"] == "3.4"
    assert out["citations"] == [
        {"section_id": "3.4", "title": SECTIONS["3.4"].title, "text": SECTIONS["3.4"].text}
    ]


def test_two_adds_cite_each_section_once(repo: CountingRepository) -> None:
    calls = [add_call("c1"), add_call("c2", amount=19)]
    harness = Harness(repo, [AIMessage("", tool_calls=calls), AIMessage("Saved both.")])

    out = harness.say("Add two lunches")

    assert [c["section_id"] for c in out["citations"]] == ["3.4"]


def test_compliant_add_has_no_citations(repo: CountingRepository) -> None:
    harness = Harness(
        repo, [AIMessage("", tool_calls=[add_call(city="Denver")]), AIMessage("Saved.")]
    )

    out = harness.say("Add 18 for lunch in Denver")

    assert out.get("citations", []) == []


def test_a_tool_exception_becomes_an_error_tool_message(
    repo: CountingRepository, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(draft: ExpenseDraft) -> Expense:
        raise ConnectionError("db.internal:5432 refused")

    monkeypatch.setattr(repo, "add", broken)
    calls = [add_call("c1"), call("list_expenses", {}, "c2")]
    harness = Harness(repo, [AIMessage("", tool_calls=calls), AIMessage("I couldn't save it.")])

    out = harness.say("Add 72 for dinner, then list")

    failed, listed = tool_messages(out)
    assert failed.tool_call_id == "c1"
    assert json.loads(failed.text) == {"error": TOOL_FAILED}
    assert json.loads(listed.text)["count"] == 0
    assert out["messages"][-1].text == "I couldn't save it."
    assert "db.internal" in caplog.text


# Audit trail


@pytest.mark.parametrize(
    ("answer", "decision", "reason"),
    [
        ({"decision": "approve"}, "approve", None),
        ({"decision": "reject", "reason": "Wrong one"}, "reject", "Wrong one"),
        ("maybe", "reject", None),
    ],
)
def test_a_decision_is_recorded_with_what_was_shown(
    repo: CountingRepository, answer: Any, decision: str, reason: str | None
) -> None:
    harness = delete_first(repo)
    harness.say("Delete the coffee")
    assert harness.approvals.recent("E1001") == []

    harness.resume(answer)

    [row] = harness.approvals.recent("E1001")
    assert (row.thread_id, row.decision, row.reason) == ("t1", decision, reason)
    assert row.expense_ids == [1]
    assert [(e["id"], e["amount"], e["description"]) for e in row.expenses] == [(1, 4, "coffee")]


def test_nothing_is_deleted_when_the_decision_cannot_be_recorded(
    repo: CountingRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = delete_first(repo)
    harness.say("Delete the coffee")

    def broken(*args: Any) -> None:
        raise ConnectionError("database down")

    with monkeypatch.context() as patch:
        patch.setattr(harness.approvals, "record", broken)
        with pytest.raises(ConnectionError):
            harness.resume({"decision": "approve"})
    assert repo.deletes == 0

    harness.resume({"decision": "approve"})  # Still waiting, so the user can answer again.
    assert repo.deletes == 1
    assert len(harness.approvals.recent("E1001")) == 1
