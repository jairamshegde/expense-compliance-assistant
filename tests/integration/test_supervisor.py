"""The full app with a scripted router and a fake agent model."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.agents.policy.workflow import Citation, PolicyReply
from expense_compliance.employees.repository import get_employee
from expense_compliance.expenses.models import ExpenseDraft
from expense_compliance.expenses.repository import JsonExpenseRepository
from expense_compliance.orchestration.supervisor import FALLBACK, NOT_AVAILABLE, build_app
from tests.integration.fakes import FakeToolModel


class ScriptedRouter:
    """Returns planned routes in order and records what it was asked."""

    def __init__(self, *routes: dict[str, Any] | Exception) -> None:
        self.routes = list(routes)
        self.prompts: list[Any] = []

    def __call__(self, prompt: Any) -> dict[str, Any]:
        self.prompts.append(prompt)
        route = self.routes.pop(0)
        if isinstance(route, Exception):
            raise route
        return route


def plan(*agents: str, reply: str = "") -> dict[str, Any]:
    return {"agents": list(agents), "reply": reply}


MEAL_LIMITS = Citation("3.1", "Meal limits", "3.1 **Meal limits.** ...")


class FakePolicyAgent:
    """Answers every question with the same cited reply and records what it saw."""

    def __init__(self) -> None:
        self.seen: list[list[AnyMessage]] = []

    def __call__(self, messages: Sequence[AnyMessage]) -> PolicyReply:
        self.seen.append(list(messages))
        return PolicyReply("Dinner is limited to 60.", [MEAL_LIMITS], covered=True)


class App:
    def __init__(
        self,
        tmp_path: Path,
        router: ScriptedRouter,
        replies: list[AIMessage],
        model: type[FakeToolModel] = FakeToolModel,
        policy: FakePolicyAgent | None = None,
    ) -> None:
        self.repo = JsonExpenseRepository(tmp_path / "expenses.json")
        self.policy = policy or FakePolicyAgent()
        self.app = build_app(
            model(messages=iter(replies)),
            RunnableLambda(router),
            InMemorySaver(),
            self.policy,
        )
        self.config: Any = {"configurable": {"thread_id": "t1"}}
        self.context = AgentContext(employee=get_employee("E1001"), repo=self.repo)

    def say(self, text: str) -> dict[str, Any]:
        return self.app.invoke(
            {"messages": [HumanMessage(text)]}, self.config, context=self.context
        )

    def resume(self, value: Any) -> dict[str, Any]:
        return self.app.invoke(Command(resume=value), self.config, context=self.context)


def replies(out: dict[str, Any]) -> list[str]:
    return [m.text for m in out["messages"] if isinstance(m, AIMessage) and m.text]


def test_dispatch_visits_agents_in_plan_order(tmp_path: Path) -> None:
    router = ScriptedRouter(plan("policy_agent", "expense_agent", "insights_agent"))
    app = App(tmp_path, router, [AIMessage("Your total is 42.")])

    out = app.say("Is a 70 dinner allowed? Also my total, and any trends?")

    assert replies(out) == [
        "Dinner is limited to 60.",
        "Your total is 42.",
        NOT_AVAILABLE["insights_agent"],
    ]


def test_policy_agent_reply_carries_its_citations(tmp_path: Path) -> None:
    app = App(tmp_path, ScriptedRouter(plan("policy_agent")), [])

    out = app.say("What's the dinner limit in Chicago?")

    assert replies(out) == ["Dinner is limited to 60."]
    assert out["citations"] == [
        {"section_id": "3.1", "title": "Meal limits", "text": "3.1 **Meal limits.** ..."}
    ]
    assert out["last_agent"] == "policy_agent"
    assert app.policy.seen[0][-1].text == "What's the dinner limit in Chicago?"


def test_not_available_replies_keep_last_agent(tmp_path: Path) -> None:
    router = ScriptedRouter(plan("expense_agent", "report_agent"))
    app = App(tmp_path, router, [AIMessage("Your total is 42.")])

    out = app.say("My total, then a report")

    assert out["last_agent"] == "expense_agent"


def test_repeated_agents_run_once(tmp_path: Path) -> None:
    router = ScriptedRouter(plan("expense_agent", "expense_agent"))
    app = App(tmp_path, router, [AIMessage("Done.")])

    out = app.say("Total, and the total again")

    assert replies(out) == ["Done."]


def test_router_failure_gives_the_fallback_reply(tmp_path: Path) -> None:
    app = App(tmp_path, ScriptedRouter(ValueError("bad output")), [])

    out = app.say("hello")

    assert replies(out) == [FALLBACK]
    assert out["last_agent"] == "supervisor"


@pytest.mark.parametrize(
    ("reply", "expected"), [("Hi! Want to log an expense?", None), ("", FALLBACK)]
)
def test_declined_messages_get_the_routers_reply(
    tmp_path: Path, reply: str, expected: str | None
) -> None:
    app = App(tmp_path, ScriptedRouter(plan(reply=reply)), [])

    out = app.say("hi")

    assert replies(out) == [expected or reply]


def test_router_sees_who_wrote_the_last_reply(tmp_path: Path) -> None:
    router = ScriptedRouter(plan("expense_agent"), plan("expense_agent"))
    app = App(tmp_path, router, [AIMessage("Did you have a receipt?"), AIMessage("Saved.")])

    app.say("Add 95 for client dinner")
    app.say("yes")

    second_view = router.prompts[1][1].content
    assert "written by: expense_agent" in second_view
    assert "Assistant: Did you have a receipt?" in second_view


def test_approval_resumes_the_agent_without_the_router(tmp_path: Path) -> None:
    router = ScriptedRouter(plan("expense_agent"))
    delete = {"name": "delete_expenses", "args": {"expense_ids": [1]}, "id": "c1"}
    app = App(tmp_path, router, [AIMessage("", tool_calls=[delete]), AIMessage("Deleted.")])
    app.repo.add(
        ExpenseDraft.model_validate(
            {
                "employee_id": "E1001",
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
    )

    paused = app.say("Delete the coffee")
    out = app.resume({"decision": "approve"})

    assert "__interrupt__" in paused
    assert app.repo.for_employee("E1001") == []
    assert replies(out)[-1] == "Deleted."
    assert len(router.prompts) == 1


# Policy check on add


def add_dinner() -> AIMessage:
    args = {
        "amount": 72,
        "category": "meals",
        "description": "dinner",
        "meal": "dinner",
        "has_receipt": True,
        "working_late": False,
    }
    return AIMessage("", tool_calls=[{"name": "add_expense", "args": args, "id": "c1"}])


def test_check_runs_in_a_two_agent_request(tmp_path: Path) -> None:
    router = ScriptedRouter(plan("expense_agent", "policy_agent"))
    app = App(tmp_path, router, [add_dinner(), AIMessage("Saved.")])

    out = app.say("Add 72 for dinner, and what is the dinner limit?")

    [saved] = app.repo.for_employee("E1001")
    assert saved.amount == 72
    [result] = [json.loads(m.text) for m in out["messages"] if isinstance(m, ToolMessage)]
    assert [f["section"] for f in result["policy_check"]["findings"]] == ["3.4"]
    assert [c["section_id"] for c in out["citations"]] == [
        "3.1"
    ]  # The policy agent's, written last.


def test_expense_reply_drops_earlier_policy_citations(tmp_path: Path) -> None:
    router = ScriptedRouter(plan("policy_agent"), plan("expense_agent"))
    app = App(tmp_path, router, [AIMessage("Your total is 42.")])

    app.say("What's the dinner limit?")
    out = app.say("What's my total?")

    assert replies(out)[-1] == "Your total is 42."
    assert out["citations"] == []


def test_check_citations_survive_a_delete_approval(tmp_path: Path) -> None:
    delete = AIMessage(
        "", tool_calls=[{"name": "delete_expenses", "args": {"expense_ids": [1]}, "id": "c2"}]
    )
    router = ScriptedRouter(plan("expense_agent"))
    app = App(tmp_path, router, [add_dinner(), delete, AIMessage("Done.")])

    app.say("Add 72 for dinner, then delete it")
    out = app.resume({"decision": "approve"})

    assert [c["section_id"] for c in out["citations"]] == ["3.4"]


def test_direct_reply_drops_earlier_policy_citations(tmp_path: Path) -> None:
    router = ScriptedRouter(plan("policy_agent"), plan(reply="Hello!"))
    app = App(tmp_path, router, [])

    app.say("What's the dinner limit?")
    out = app.say("Hi")

    assert replies(out)[-1] == "Hello!"
    assert out["citations"] == []
