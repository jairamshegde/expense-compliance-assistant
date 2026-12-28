"""Conversations on real Postgres checkpoints: a paused delete survives a restart, and a
disconnect after a save is recorded."""

import asyncio
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda
from langgraph.types import Command

from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.approvals.store import PostgresApprovalLog
from expense_compliance.core.database import Database
from expense_compliance.employees.repository import get_employee
from expense_compliance.expenses.models import ExpenseDraft
from expense_compliance.expenses.postgres import PostgresExpenseRepository
from expense_compliance.orchestration.supervisor import App, build_app
from tests.conftest import make_sandbox
from tests.integration.fakes import FakeToolModel
from tests.integration.test_api import DINNER, call
from tests.integration.test_failures import SAVED, SlowAfterScript, read_until
from tests.integration.test_supervisor import FakePolicyAgent, ScriptedRouter, plan

CONFIG: Any = {"configurable": {"thread_id": "t1"}}
COFFEE = ExpenseDraft.model_validate(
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


def app_on(db: Database, router: ScriptedRouter, replies: list[AIMessage]) -> App:
    model = FakeToolModel(messages=iter(replies))
    return build_app(model, RunnableLambda(router), db.checkpointer, FakePolicyAgent())


@pytest.mark.db
def test_paused_delete_resumes_after_restart(db_url: str) -> None:
    sid = make_sandbox(db_url)

    async def main() -> None:
        before = Database(db_url)
        await before.open()
        repo = PostgresExpenseRepository(before.pool, sid)
        coffee = repo.add(COFFEE)
        delete = {"name": "delete_expenses", "args": {"expense_ids": [coffee.id]}, "id": "c1"}
        app = app_on(
            before, ScriptedRouter(plan("expense_agent")), [AIMessage("", tool_calls=[delete])]
        )
        context = AgentContext(employee=get_employee("E1001"), repo=repo)
        await app.ainvoke(
            {"messages": [HumanMessage("Delete the coffee")]}, CONFIG, context=context
        )
        assert len((await app.aget_state(CONFIG)).interrupts) == 1
        await before.close()

        after = Database(db_url)
        await after.open()
        repo = PostgresExpenseRepository(after.pool, sid)
        approvals = PostgresApprovalLog(after.pool, sid)
        # A resume does not route, so the new router has no plans.
        app = app_on(after, ScriptedRouter(), [AIMessage("Deleted.")])
        context = AgentContext(employee=get_employee("E1001"), repo=repo, approvals=approvals)
        assert len((await app.aget_state(CONFIG)).interrupts) == 1

        out = await app.ainvoke(Command(resume={"decision": "approve"}), CONFIG, context=context)

        assert repo.for_employee("E1001") == []
        [row] = approvals.recent("E1001")
        assert (row.decision, row.expense_ids) == ("approve", [coffee.id])
        assert row.expenses[0]["description"] == "coffee"
        assert [m.text for m in out["messages"] if isinstance(m, AIMessage)][-1] == "Deleted."
        await after.close()

    asyncio.run(main())


@pytest.mark.db
def test_disconnect_after_a_save_is_recorded(db_url: str) -> None:
    sid = make_sandbox(db_url)

    async def main() -> None:
        db = Database(db_url)
        await db.open()
        repo = PostgresExpenseRepository(db.pool, sid)
        app = build_app(
            SlowAfterScript(messages=iter([call("add_expense", DINNER, "c1")])),
            RunnableLambda(ScriptedRouter(plan("expense_agent"))),
            db.checkpointer,
            FakePolicyAgent(),
        )
        context = AgentContext(employee=get_employee("E1001"), repo=repo)

        await read_until(app, context, "tool_result", hang_up_in_read=True)

        state = await app.aget_state(CONFIG)
        assert [m.text for m in state.values["messages"]] == ["Add 72 for dinner", SAVED]
        assert len(repo.for_employee("E1001")) == 1
        await db.close()

    asyncio.run(main())
