"""Each login is its own sandbox: threads of another session are invisible, and reset."""

from pathlib import Path

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from expense_compliance.auth.tokens import read_token
from tests.integration.fakes_auth import SECRET, MemorySandboxStore, api_client, log_in
from tests.integration.test_api import DINNER, call, names
from tests.integration.test_supervisor import App, ScriptedRouter, plan

NOT_FOUND = "Conversation not found."


def two_sessions(
    tmp_path: Path, router: ScriptedRouter, replies: list[AIMessage]
) -> tuple[TestClient, TestClient, MemorySandboxStore]:
    """Two logins on one app. Each gets its own sandbox and cookie jar."""
    app = App(tmp_path, router, replies)
    sandboxes = MemorySandboxStore()
    a = log_in(api_client(app.app, app.repo, sandboxes=sandboxes, web_dist=tmp_path / "none"))
    b = log_in(TestClient(a.app, base_url="https://testserver"))
    return a, b, sandboxes


def test_other_sessions_thread_is_404(tmp_path: Path) -> None:
    a, b, _ = two_sessions(tmp_path, ScriptedRouter(plan(reply="Hi.")), [])
    thread_id = a.post("/api/v1/chat", json={"message": "hello"}).headers["x-thread-id"]

    for response in (
        b.post("/api/v1/chat", json={"thread_id": thread_id, "message": "mine now"}),
        b.post("/api/v1/resume", json={"thread_id": thread_id, "decision": "approve"}),
        b.get(f"/api/v1/threads/{thread_id}"),
        b.patch(f"/api/v1/threads/{thread_id}", json={"title": "Taken"}),
        b.delete(f"/api/v1/threads/{thread_id}"),
    ):
        assert response.status_code == 404
        assert response.json()["detail"] == NOT_FOUND

    thread = a.get(f"/api/v1/threads/{thread_id}")
    assert thread.status_code == 200
    assert thread.json()["title"] == "hello"


def test_thread_list_is_per_session(tmp_path: Path) -> None:
    a, b, _ = two_sessions(tmp_path, ScriptedRouter(plan(reply="Hi.")), [])
    a.post("/api/v1/chat", json={"message": "hello"})

    assert b.get("/api/v1/threads").json() == []
    assert len(a.get("/api/v1/threads").json()) == 1


def test_reset_clears_threads_and_pending_approvals(tmp_path: Path) -> None:
    a, _, sandboxes = two_sessions(
        tmp_path,
        ScriptedRouter(plan("expense_agent"), plan("expense_agent")),
        [
            call("add_expense", DINNER, "c1"),
            AIMessage("Saved."),
            call("delete_expenses", {"expense_ids": [1]}, "c2"),
        ],
    )
    thread_id = a.post("/api/v1/chat", json={"message": "Add 72 for dinner"}).headers["x-thread-id"]
    paused = a.post("/api/v1/chat", json={"thread_id": thread_id, "message": "Delete it"})
    assert "interrupt" in names(paused)

    assert a.post("/api/v1/reset").status_code == 204

    assert a.get("/api/v1/threads").json() == []
    resumed = a.post("/api/v1/resume", json={"thread_id": thread_id, "decision": "approve"})
    assert resumed.status_code == 404
    assert sandboxes.refilled == [read_token(a.cookies["session"], SECRET)["sid"]]


def test_reset_needs_a_login(tmp_path: Path) -> None:
    app = App(tmp_path, ScriptedRouter(), [])
    api = api_client(app.app, app.repo, web_dist=tmp_path / "none")

    assert api.post("/api/v1/reset").status_code == 401
