"""The web API with a scripted router and a fake agent model."""

import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from httpx import Response
from langchain_core.messages import AIMessage

from expense_compliance.auth.tokens import read_token
from expense_compliance.conversations.sse import ERROR_MESSAGE
from expense_compliance.conversations.store import MemoryThreadStore, Owner
from tests.integration.fakes_auth import SECRET, api_client, log_in
from tests.integration.test_supervisor import App, ScriptedRouter, plan


def client(tmp_path: Path, router: ScriptedRouter, replies: list[AIMessage]) -> TestClient:
    app = App(tmp_path, router, replies)
    return log_in(api_client(app.app, app.repo))


def events(response: Response) -> list[tuple[str, dict[str, Any]]]:
    out = []
    for block in response.text.strip().split("\n\n"):
        name, data = block.split("\n")
        out.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return out


def names(response: Response) -> list[str]:
    """Event names, with a run of tokens shown once."""
    out: list[str] = []
    for name, _ in events(response):
        if not (name == "token" and out and out[-1] == "token"):
            out.append(name)
    return out


def call(name: str, args: dict[str, Any], call_id: str) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": call_id}])


DINNER = {
    "amount": 72,
    "category": "meals",
    "description": "dinner",
    "meal": "dinner",
    "has_receipt": True,
    "working_late": False,
}


def test_health_stays_at_the_root(tmp_path: Path) -> None:
    api = client(tmp_path, ScriptedRouter(), [])

    assert api.get("/health").json() == {"status": "ok"}
    assert api.get("/api/v1/health").status_code == 404


def test_old_root_paths_are_gone(tmp_path: Path) -> None:
    app = App(tmp_path, ScriptedRouter(), [])
    api = log_in(api_client(app.app, app.repo, web_dist=tmp_path / "no-dist"))

    assert api.post("/chat", json={"message": "hi"}).status_code == 404
    assert api.get("/threads").status_code == 404


def test_add_streams_steps_reply_and_citations(tmp_path: Path) -> None:
    api = client(
        tmp_path,
        ScriptedRouter(plan("expense_agent")),
        [call("add_expense", DINNER, "c1"), AIMessage("Saved the dinner.")],
    )

    response = api.post("/api/v1/chat", json={"message": "Add 72 for dinner"})

    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-thread-id"]
    assert names(response) == ["route", "tool_call", "tool_result", "token", "citations", "done"]
    by_name = dict(events(response))
    assert by_name["tool_call"]["id"] == by_name["tool_result"]["id"] == "c1"
    assert by_name["tool_result"]["content"]["policy_check"]["verdict"] == "violation"
    tokens = [p["text"] for n, p in events(response) if n == "token"]
    assert "".join(tokens) == "Saved the dinner."
    assert [c["section_id"] for c in by_name["citations"]["citations"]] == ["3.4"]


def test_delete_pauses_then_resumes_on_approve(tmp_path: Path) -> None:
    api = client(
        tmp_path,
        ScriptedRouter(plan("expense_agent"), plan("expense_agent")),
        [
            call("add_expense", DINNER, "c1"),
            AIMessage("Saved."),
            call("delete_expenses", {"expense_ids": [1]}, "c2"),
            AIMessage("Deleted it."),
        ],
    )
    thread_id = api.post("/api/v1/chat", json={"message": "Add 72 for dinner"}).headers[
        "x-thread-id"
    ]

    paused = api.post("/api/v1/chat", json={"thread_id": thread_id, "message": "Delete it"})

    assert names(paused) == ["route", "tool_call", "interrupt", "done"]
    waiting = dict(events(paused))["interrupt"]["deletes"][0]
    assert [e["id"] for e in waiting["expenses"]] == [1]
    assert api.get(f"/api/v1/threads/{thread_id}").json()["interrupt"]["deletes"][0] == waiting
    blocked = api.post("/api/v1/chat", json={"thread_id": thread_id, "message": "Hello"})
    assert blocked.status_code == 409

    resumed = api.post("/api/v1/resume", json={"thread_id": thread_id, "decision": "approve"})

    assert names(resumed) == ["tool_result", "token", "done"]
    assert dict(events(resumed))["tool_result"]["content"]["deleted"][0]["id"] == 1
    thread = api.get(f"/api/v1/threads/{thread_id}").json()
    assert thread["interrupt"] is None
    assert thread["messages"] == [
        {"role": "user", "text": "Add 72 for dinner"},
        {"role": "assistant", "text": "Saved."},
        {"role": "user", "text": "Delete it"},
        {"role": "assistant", "text": "Deleted it."},
    ]


def test_resume_without_a_pending_approval_is_rejected(tmp_path: Path) -> None:
    api = client(tmp_path, ScriptedRouter(plan(reply="Hi.")), [])
    thread_id = api.post("/api/v1/chat", json={"message": "hello"}).headers["x-thread-id"]

    response = api.post("/api/v1/resume", json={"thread_id": thread_id, "decision": "approve"})

    assert response.status_code == 409


def test_resume_on_an_unknown_thread_is_not_found(tmp_path: Path) -> None:
    api = client(tmp_path, ScriptedRouter(), [])

    response = api.post("/api/v1/resume", json={"thread_id": "t-none", "decision": "approve"})

    assert response.status_code == 404


def test_unknown_thread_is_not_found(tmp_path: Path) -> None:
    assert client(tmp_path, ScriptedRouter(), []).get("/api/v1/threads/t-none").status_code == 404


def test_empty_message_is_rejected(tmp_path: Path) -> None:
    assert (
        client(tmp_path, ScriptedRouter(), [])
        .post("/api/v1/chat", json={"message": ""})
        .status_code
        == 422
    )


def test_failed_run_ends_with_error_then_done(tmp_path: Path) -> None:
    # The fake model has no replies left, so the expense agent raises.
    api = client(tmp_path, ScriptedRouter(plan("expense_agent")), [])

    response = api.post("/api/v1/chat", json={"message": "Add 4 for coffee"})

    assert names(response) == ["route", "error", "done"]
    assert dict(events(response))["error"] == {"message": ERROR_MESSAGE}


def test_direct_reply_comes_as_one_token(tmp_path: Path) -> None:
    api = client(tmp_path, ScriptedRouter(plan(reply="Hi! I can log expenses.")), [])

    response = api.post("/api/v1/chat", json={"message": "hi"})

    assert names(response) == ["token", "done"]
    assert events(response)[0][1]["text"] == "Hi! I can log expenses."


# Conversations, profile and the web client


def chats(tmp_path: Path, *replies: str, model: str | None = "gpt-test") -> TestClient:
    routes = [plan(reply=r) for r in replies]
    app = App(tmp_path, ScriptedRouter(*routes), [])
    return log_in(api_client(app.app, app.repo, model=model, web_dist=tmp_path / "none"))


def start(api: TestClient, message: str) -> str:
    return api.post("/api/v1/chat", json={"message": message}).headers["x-thread-id"]


def test_threads_are_listed_newest_first_with_first_message_titles(tmp_path: Path) -> None:
    api = chats(tmp_path, "Hi.", "Hello.", "Sure.")
    first = start(api, "What's the   dinner limit in London?")
    second = start(api, "x" * 80)
    api.post("/api/v1/chat", json={"thread_id": first, "message": "And lunch?"})

    listed = api.get("/api/v1/threads").json()

    assert [t["thread_id"] for t in listed] == [first, second]
    assert listed[0]["title"] == "What's the dinner limit in London?"
    assert listed[1]["title"] == "x" * 59 + "…"


def test_rename_changes_the_title_everywhere(tmp_path: Path) -> None:
    api = chats(tmp_path, "Hi.")
    thread_id = start(api, "hello")

    renamed = api.patch(f"/api/v1/threads/{thread_id}", json={"title": "  London   trip "})

    assert renamed.json() == {"thread_id": thread_id, "title": "London trip"}
    assert api.get("/api/v1/threads").json()[0]["title"] == "London trip"
    assert api.get(f"/api/v1/threads/{thread_id}").json()["title"] == "London trip"


def test_renamed_title_survives_a_new_message(tmp_path: Path) -> None:
    api = chats(tmp_path, "Hi.", "Sure.")
    thread_id = start(api, "hello")
    api.patch(f"/api/v1/threads/{thread_id}", json={"title": "Team dinner"})

    api.post("/api/v1/chat", json={"thread_id": thread_id, "message": "And lunch?"})

    assert api.get(f"/api/v1/threads/{thread_id}").json()["title"] == "Team dinner"
    assert api.get("/api/v1/threads").json()[0]["title"] == "Team dinner"


def test_rename_rejects_a_blank_title_and_an_unknown_thread(tmp_path: Path) -> None:
    api = chats(tmp_path, "Hi.")
    thread_id = start(api, "hello")

    assert api.patch(f"/api/v1/threads/{thread_id}", json={"title": "   "}).status_code == 422
    assert api.patch("/api/v1/threads/t-none", json={"title": "x"}).status_code == 404


def test_delete_removes_the_conversation_only(tmp_path: Path) -> None:
    app = App(
        tmp_path,
        ScriptedRouter(plan("expense_agent")),
        [call("add_expense", DINNER, "c1"), AIMessage("Saved.")],
    )
    api = log_in(api_client(app.app, app.repo, web_dist=tmp_path / "none"))
    thread_id = start(api, "Add 72 for dinner")

    assert api.delete(f"/api/v1/threads/{thread_id}").status_code == 204

    assert api.get("/api/v1/threads").json() == []
    assert api.get(f"/api/v1/threads/{thread_id}").status_code == 404
    assert api.delete(f"/api/v1/threads/{thread_id}").status_code == 404
    assert len(app.repo.for_employee("E1001")) == 1


def test_delete_removes_a_listed_thread_that_has_no_messages(tmp_path: Path) -> None:
    # A run that never wrote a checkpoint still leaves its row in the thread list.
    threads = MemoryThreadStore()
    app = App(tmp_path, ScriptedRouter(), [])
    api = log_in(api_client(app.app, app.repo, web_dist=tmp_path / "none", threads=threads))
    sid = read_token(api.cookies["session"], SECRET)["sid"]
    asyncio.run(threads.touch(Owner(sid, "E1001"), "t-empty", "hello"))

    assert api.delete("/api/v1/threads/t-empty").status_code == 204

    assert api.get("/api/v1/threads").json() == []


def test_me_shows_the_employee_and_model(tmp_path: Path) -> None:
    me = chats(tmp_path).get("/api/v1/me").json()

    assert me == {
        "username": "demo",
        "tier": "demo",
        "employee_id": "E1001",
        "name": "Priya Sharma",
        "title": "Account Executive",
        "model": "gpt-test",
        "turns_left": 7,
        "provider": "primary",
        "fallback_available": False,
        "employees": [],
    }


def test_built_web_client_is_served_at_the_root(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>chat</html>")
    app = App(tmp_path, ScriptedRouter(), [])
    api = log_in(api_client(app.app, app.repo, web_dist=dist))

    assert api.get("/").text == "<html>chat</html>"
    assert api.get("/health").json() == {"status": "ok"}


def test_long_message_is_refused_before_the_model(tmp_path: Path) -> None:
    router = ScriptedRouter(plan(reply="Hi."))
    api = client(tmp_path, router, [])
    long = " a" * 201

    chat = api.post("/api/v1/chat", json={"message": long})
    resume = api.post(
        "/api/v1/resume", json={"thread_id": "t-any", "decision": "reject", "reason": long}
    )

    assert (chat.status_code, chat.json()["detail"]) == (422, "Keep your message under 200 tokens.")
    assert resume.status_code == 422
    assert router.prompts == []
    assert api.get("/api/v1/threads").json() == []


def test_api_docs_can_be_turned_off(tmp_path: Path) -> None:
    app = App(tmp_path, ScriptedRouter(), [])
    api = api_client(app.app, app.repo, web_dist=tmp_path / "none", api_docs=False)

    for path in ("/docs", "/redoc", "/openapi.json"):
        assert api.get(path).status_code == 404
    assert api.get("/health").status_code == 200
