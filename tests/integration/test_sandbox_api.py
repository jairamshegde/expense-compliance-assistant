"""Each login is its own sandbox: threads of another session are invisible."""

from pathlib import Path

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from tests.integration.fakes_auth import MemorySandboxStore, api_client, log_in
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
