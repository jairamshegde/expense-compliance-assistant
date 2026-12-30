"""GET /approvals: the session's delete decisions."""

from pathlib import Path

from langchain_core.messages import AIMessage

from tests.integration.fakes import MemoryApprovalLog
from tests.integration.fakes_auth import api_client, log_in
from tests.integration.test_api import DINNER, call
from tests.integration.test_supervisor import App, ScriptedRouter, plan


def test_a_rejected_delete_is_listed_after_its_conversation_is_gone(tmp_path: Path) -> None:
    app = App(
        tmp_path,
        ScriptedRouter(plan("expense_agent")),
        [
            call("add_expense", DINNER, "c1"),
            call("delete_expenses", {"expense_ids": [1, 99]}, "c2"),
            AIMessage("Kept it."),
        ],
    )
    api = log_in(api_client(app.app, app.repo))
    first = api.post("/api/v1/chat", json={"message": "Add 72 for dinner, then delete it"})
    thread_id = first.headers["x-thread-id"]
    api.post(
        "/api/v1/resume",
        json={"thread_id": thread_id, "decision": "reject", "reason": "Needed for the claim"},
    )
    api.delete(f"/api/v1/threads/{thread_id}")

    [row] = api.get("/api/v1/approvals").json()

    assert row.pop("decided_at").endswith("+00:00")
    [expense] = row.pop("expenses")
    assert (expense["id"], expense["amount"], expense["description"]) == (1, 72, "dinner")
    assert "employee_id" not in expense
    assert row == {
        "thread_id": thread_id,
        "tool_call_id": "c2",
        "decision": "reject",
        "reason": "Needed for the claim",
        "expense_ids": [1, 99],
    }


def test_another_employees_rows_are_not_listed(tmp_path: Path) -> None:
    app = App(tmp_path, ScriptedRouter(), [])
    approvals = MemoryApprovalLog()
    approvals.record("E1002", "t1", "c1", "approve", None, [1], [])
    api = log_in(api_client(app.app, app.repo, approvals=approvals))

    assert api.get("/api/v1/approvals").json() == []


def test_approvals_need_a_login(tmp_path: Path) -> None:
    app = App(tmp_path, ScriptedRouter(), [])

    assert api_client(app.app, app.repo).get("/api/v1/approvals").status_code == 401
