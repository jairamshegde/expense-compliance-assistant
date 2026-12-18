"""Tier limits on chat, resume and login."""

from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from expense_compliance.auth.tokens import read_token
from tests.integration.fakes_auth import (
    DEMO_PASSWORD,
    PRESENTER_PASSWORD,
    SECRET,
    MemorySandboxStore,
    MemoryUsageStore,
    api_client,
    both_users,
    log_in,
)
from tests.integration.test_api import DINNER, call, events, names
from tests.integration.test_supervisor import App, ScriptedRouter, plan

TURNS = "You've used all 7 messages in this demo session. Log in again to start a new one."
DEMO_DAILY = "The demo has reached today's usage limit. Try again tomorrow."
DEMO_ID = 1


def today() -> object:
    return datetime.now(UTC).date()


def setup(
    tmp_path: Path,
    router: ScriptedRouter,
    replies: list[AIMessage] | None = None,
    user: str = "demo",
) -> tuple[TestClient, MemoryUsageStore]:
    app = App(tmp_path, router, replies or [])
    usage = MemoryUsageStore()
    api = api_client(
        app.app,
        app.repo,
        users=both_users(),
        sandboxes=MemorySandboxStore(),
        usage=usage,
        web_dist=tmp_path / "none",
    )
    if user == "presenter":
        return log_in(api, "presenter", PRESENTER_PASSWORD), usage
    return log_in(api), usage


def sid(api: TestClient) -> str:
    return str(read_token(api.cookies["session"], SECRET)["sid"])


def hi(n: int) -> ScriptedRouter:
    return ScriptedRouter(*[plan(reply="Hi.") for _ in range(n)])


def test_demo_gets_seven_turns(tmp_path: Path) -> None:
    api, _ = setup(tmp_path, hi(7))
    assert api.get("/api/v1/me").json()["turns_left"] == 7

    for _ in range(7):
        assert names(api.post("/api/v1/chat", json={"message": "hello"}))[-1] == "done"
    eighth = api.post("/api/v1/chat", json={"message": "hello"})

    assert eighth.status_code == 200
    assert events(eighth) == [("limit", {"which": "turns", "message": TURNS}), ("done", {})]
    assert api.get("/api/v1/me").json()["turns_left"] == 0
    assert len(api.get("/api/v1/threads").json()) == 7


def test_reset_does_not_give_more_turns(tmp_path: Path) -> None:
    api, _ = setup(tmp_path, hi(7))
    for _ in range(7):
        api.post("/api/v1/chat", json={"message": "hello"})

    assert api.post("/api/v1/reset").status_code == 204
    after = api.post("/api/v1/chat", json={"message": "hello"})

    assert names(after) == ["limit", "done"]


def test_failed_run_still_counts_the_turn(tmp_path: Path) -> None:
    # The fake model has no replies left, so the expense agent raises.
    api, _ = setup(tmp_path, ScriptedRouter(plan("expense_agent")))

    failed = api.post("/api/v1/chat", json={"message": "Add 4 for coffee"})

    assert names(failed) == ["route", "error", "done"]
    assert api.get("/api/v1/me").json()["turns_left"] == 6


def test_daily_ceiling_stops_chat_and_resume(tmp_path: Path) -> None:
    api, usage = setup(
        tmp_path,
        ScriptedRouter(plan("expense_agent"), plan("expense_agent")),
        [
            call("add_expense", DINNER, "c1"),
            AIMessage("Saved."),
            call("delete_expenses", {"expense_ids": [1]}, "c2"),
        ],
    )
    thread_id = api.post("/api/v1/chat", json={"message": "Add 72 for dinner"}).headers[
        "x-thread-id"
    ]
    paused = api.post("/api/v1/chat", json={"thread_id": thread_id, "message": "Delete it"})
    assert names(paused)[-2:] == ["interrupt", "done"]
    usage.rows[("other-session", DEMO_ID, today())] = [0, 500_000, 0]  # type: ignore[index]

    chat = api.post("/api/v1/chat", json={"message": "hello"})
    resume = api.post("/api/v1/resume", json={"thread_id": thread_id, "decision": "approve"})

    for response in (chat, resume):
        assert events(response) == [
            ("limit", {"which": "daily_tokens", "message": DEMO_DAILY}),
            ("done", {}),
        ]
    assert api.get(f"/api/v1/threads/{thread_id}").json()["interrupt"] is not None


def test_presenter_has_no_turn_limit(tmp_path: Path) -> None:
    api, _ = setup(tmp_path, hi(8), user="presenter")

    for _ in range(8):
        assert names(api.post("/api/v1/chat", json={"message": "hello"})) == ["token", "done"]

    assert api.get("/api/v1/me").json()["turns_left"] is None


def test_chat_records_a_turn_and_resume_records_only_tokens(tmp_path: Path) -> None:
    used = {"input_tokens": 40, "output_tokens": 6, "total_tokens": 46}
    api, usage = setup(
        tmp_path,
        ScriptedRouter(plan("expense_agent")),
        [
            call("delete_expenses", {"expense_ids": [1]}, "c1"),
            AIMessage("Deleted it.", usage_metadata=used),
        ],
    )
    thread_id = api.post("/api/v1/chat", json={"message": "Delete 1"}).headers["x-thread-id"]
    resumed = api.post("/api/v1/resume", json={"thread_id": thread_id, "decision": "approve"})

    assert names(resumed)[-1] == "done"
    assert usage.rows[(sid(api), DEMO_ID, today())] == [1, 40, 6]  # type: ignore[index]


LOGINS = "This network has used today's 3 demo logins. Try again tomorrow."


def login_client(tmp_path: Path) -> tuple[TestClient, MemorySandboxStore, MemoryUsageStore]:
    app = App(tmp_path, ScriptedRouter(), [])
    sandboxes, usage = MemorySandboxStore(), MemoryUsageStore()
    api = api_client(
        app.app,
        app.repo,
        users=both_users(),
        sandboxes=sandboxes,
        usage=usage,
        web_dist=tmp_path / "none",
    )
    return api, sandboxes, usage


def demo_login(api: TestClient) -> int:
    body = {"username": "demo", "password": DEMO_PASSWORD}
    return api.post("/api/v1/auth/login", json=body).status_code


def test_demo_gets_three_logins_per_network(tmp_path: Path) -> None:
    api, sandboxes, _ = login_client(tmp_path)

    assert [demo_login(api) for _ in range(3)] == [200, 200, 200]
    fourth = api.post("/api/v1/auth/login", json={"username": "demo", "password": DEMO_PASSWORD})
    other = TestClient(api.app, base_url="https://testserver", client=("10.0.0.2", 50000))

    assert (fourth.status_code, fourth.json()["detail"]) == (429, LOGINS)
    assert demo_login(other) == 200
    assert len(sandboxes.created) == 4
    assert demo_login(api) == 429  # A refused login is not a failed one: no lockout message.
    assert (
        api.post("/api/v1/auth/login", json={"username": "demo", "password": DEMO_PASSWORD}).json()[
            "detail"
        ]
        == LOGINS
    )


def test_presenter_has_no_login_quota(tmp_path: Path) -> None:
    api, _, _ = login_client(tmp_path)
    body = {"username": "presenter", "password": PRESENTER_PASSWORD}

    assert [api.post("/api/v1/auth/login", json=body).status_code for _ in range(4)] == [200] * 4


def test_demo_login_refused_at_the_daily_ceiling(tmp_path: Path) -> None:
    api, sandboxes, usage = login_client(tmp_path)
    usage.rows[("old-session", DEMO_ID, today())] = [0, 500_000, 0]  # type: ignore[index]

    response = api.post("/api/v1/auth/login", json={"username": "demo", "password": DEMO_PASSWORD})

    assert (response.status_code, response.json()["detail"]) == (429, DEMO_DAILY)
    assert sandboxes.created == []


def test_a_second_run_in_the_same_session_waits(tmp_path: Path) -> None:
    api, _ = setup(tmp_path, hi(2))
    running = api.app.state.running  # type: ignore[attr-defined]
    assert running.start(sid(api))

    busy = api.post("/api/v1/chat", json={"message": "hello"})

    assert busy.status_code == 409
    assert busy.json()["detail"] == "Wait for the current reply to finish."
    running.finish(sid(api))
    assert names(api.post("/api/v1/chat", json={"message": "hello"}))[-1] == "done"
    assert names(api.post("/api/v1/chat", json={"message": "hello"}))[-1] == "done"
