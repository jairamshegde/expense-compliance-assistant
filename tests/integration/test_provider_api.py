"""The presenter's fallback model: the switch, and which graph each conversation runs on."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import jwt
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from expense_compliance.auth.tokens import issue_token, read_token
from expense_compliance.conversations.store import MemoryThreadStore, Owner
from tests.integration.fakes_auth import (
    PRESENTER_PASSWORD,
    SECRET,
    api_client,
    both_users,
    log_in,
)
from tests.integration.test_api import DINNER, call, events
from tests.integration.test_supervisor import App, ScriptedRouter, plan

PRIMARY = "from primary"
FALLBACK = "from fallback"


def _app(path: Path, reply: str) -> App:
    path.mkdir()
    return App(path, ScriptedRouter(*[plan(reply=reply)] * 5), [])


def accounts(tmp_path: Path, fallback: bool = True) -> TestClient:
    """The demo and presenter accounts. The primary and fallback graphs reply differently."""
    primary = _app(tmp_path / "primary", PRIMARY)
    extra = {"fallback_graph": _app(tmp_path / "fallback", FALLBACK).app} if fallback else {}
    return api_client(
        primary.app,
        primary.repo,
        both_users(),
        web_dist=tmp_path / "none",
        model="gpt-test",
        **extra,  # type: ignore[arg-type]
    )


def presenter(tmp_path: Path, fallback: bool = True) -> TestClient:
    return log_in(accounts(tmp_path, fallback), "presenter", PRESENTER_PASSWORD)


def claims(api: TestClient) -> dict[str, object]:
    return read_token(api.cookies["session"], SECRET)


def reply_text(response: object) -> str:
    return " ".join(str(data) for _, data in events(response))  # type: ignore[arg-type]


def test_demo_cannot_switch_provider(tmp_path: Path) -> None:
    api = log_in(accounts(tmp_path))

    response = api.post("/api/v1/auth/provider", json={"provider": "fallback"})

    assert response.status_code == 403
    assert response.json()["detail"] == "Only the presenter account can switch models."


def test_switch_provider_needs_a_fallback(tmp_path: Path) -> None:
    api = presenter(tmp_path, fallback=False)

    response = api.post("/api/v1/auth/provider", json={"provider": "fallback"})

    assert response.status_code == 422
    assert response.json()["detail"] == "No fallback model is configured."


def test_unknown_provider_is_422(tmp_path: Path) -> None:
    api = presenter(tmp_path)

    assert api.post("/api/v1/auth/provider", json={"provider": "gemini"}).status_code == 422


def test_switch_provider_keeps_sid_and_employee(tmp_path: Path) -> None:
    api = presenter(tmp_path)
    before = claims(api)

    response = api.post("/api/v1/auth/provider", json={"provider": "fallback"})

    assert response.status_code == 200
    assert response.json()["provider"] == "fallback"
    after = claims(api)
    assert after["provider"] == "fallback"
    assert (after["sid"], after["employee_id"]) == (before["sid"], before["employee_id"])
    me = api.get("/api/v1/me").json()
    assert (me["provider"], me["fallback_available"]) == ("fallback", True)


def test_new_chat_after_switch_uses_fallback(tmp_path: Path) -> None:
    api = presenter(tmp_path)
    api.post("/api/v1/auth/provider", json={"provider": "fallback"})

    response = api.post("/api/v1/chat", json={"message": "hello"})

    assert FALLBACK in reply_text(response)
    assert PRIMARY not in reply_text(response)


def test_employee_switch_keeps_provider(tmp_path: Path) -> None:
    api = presenter(tmp_path)
    api.post("/api/v1/auth/provider", json={"provider": "fallback"})

    api.post("/api/v1/auth/employee", json={"employee_id": "E1003"})

    assert claims(api)["provider"] == "fallback"


def test_login_starts_on_primary(tmp_path: Path) -> None:
    api = presenter(tmp_path)
    api.post("/api/v1/auth/provider", json={"provider": "fallback"})
    api.post("/api/v1/auth/logout")

    log_in(api, "presenter", PRESENTER_PASSWORD)

    assert claims(api)["provider"] == "primary"


def test_token_without_provider_is_primary(tmp_path: Path) -> None:
    api = accounts(tmp_path)
    now = datetime.now(UTC)
    old = {
        "sub": "2",
        "tier": "presenter",
        "employee_id": "E1002",
        "sid": "sid-1",
        "ver": 0,
        "iat": now,
        "exp": now.timestamp() + 3600,
    }
    api.cookies.set("session", jwt.encode(old, SECRET, algorithm="HS256"))

    me = api.get("/api/v1/me")

    assert me.status_code == 200
    assert me.json()["provider"] == "primary"


def test_me_hides_fallback_from_demo(tmp_path: Path) -> None:
    api = log_in(accounts(tmp_path))

    me = api.get("/api/v1/me").json()

    assert (me["provider"], me["fallback_available"]) == ("primary", False)


def test_old_thread_resumes_on_its_own_provider(tmp_path: Path) -> None:
    primary = App(
        tmp_path,
        ScriptedRouter(plan("expense_agent"), plan("expense_agent")),
        [
            call("add_expense", DINNER, "c1"),
            AIMessage("Saved."),
            call("delete_expenses", {"expense_ids": [1]}, "c2"),
            AIMessage("Deleted on primary."),
        ],
    )
    fallback = _app(tmp_path / "fallback", FALLBACK)
    api = log_in(
        api_client(
            primary.app,
            primary.repo,
            both_users(),
            web_dist=tmp_path / "none",
            fallback_graph=fallback.app,
        ),
        "presenter",
        PRESENTER_PASSWORD,
    )
    thread_id = api.post("/api/v1/chat", json={"message": "Add 72"}).headers["x-thread-id"]
    paused = api.post("/api/v1/chat", json={"thread_id": thread_id, "message": "Delete it"})
    assert "interrupt" in [name for name, _ in events(paused)]
    api.post("/api/v1/auth/provider", json={"provider": "fallback"})

    resumed = api.post("/api/v1/resume", json={"thread_id": thread_id, "decision": "approve"})

    tokens = [data["text"] for name, data in events(resumed) if name == "token"]
    assert "".join(tokens) == "Deleted on primary."


def test_old_thread_chat_stays_on_primary(tmp_path: Path) -> None:
    api = presenter(tmp_path)
    thread_id = api.post("/api/v1/chat", json={"message": "hello"}).headers["x-thread-id"]
    api.post("/api/v1/auth/provider", json={"provider": "fallback"})

    response = api.post("/api/v1/chat", json={"thread_id": thread_id, "message": "again"})

    assert PRIMARY in reply_text(response)
    assert FALLBACK not in reply_text(response)


def test_fallback_thread_without_fallback_is_409(tmp_path: Path) -> None:
    threads = MemoryThreadStore()
    primary = _app(tmp_path / "primary", PRIMARY)
    api = log_in(
        api_client(
            primary.app, primary.repo, both_users(), web_dist=tmp_path / "none", threads=threads
        ),
        "presenter",
        PRESENTER_PASSWORD,
    )
    owner = Owner(str(claims(api)["sid"]), "E1002")
    asyncio.run(threads.touch(owner, "t-old", "hello", provider="fallback"))

    for path, body in (
        ("/api/v1/chat", {"thread_id": "t-old", "message": "again"}),
        ("/api/v1/resume", {"thread_id": "t-old", "decision": "approve"}),
    ):
        response = api.post(path, json=body)

        assert response.status_code == 409
        assert response.json()["detail"] == (
            "This conversation used the fallback model, which is no longer configured. "
            "Start a new conversation."
        )


def test_session_on_removed_fallback_uses_primary(tmp_path: Path) -> None:
    api = presenter(tmp_path, fallback=False)
    user = asyncio.run(both_users().get(2))
    assert user is not None
    sid = str(claims(api)["sid"])
    # A cookie from before a restart that dropped the fallback.
    domain = next(iter(api.cookies.jar)).domain
    api.cookies.clear()
    token = issue_token(user, sid, SECRET, datetime.now(UTC), provider="fallback")
    api.cookies.set("session", token, domain=domain)

    chat = api.post("/api/v1/chat", json={"message": "hello"})
    thread_id = chat.headers["x-thread-id"]

    assert PRIMARY in reply_text(chat)
    assert api.get(f"/api/v1/threads/{thread_id}").status_code == 200
    assert api.post("/api/v1/reset").status_code == 204
    me = api.get("/api/v1/me").json()
    assert (me["provider"], me["model"]) == ("primary", "gpt-test")
    back = api.post("/api/v1/auth/provider", json={"provider": "primary"})
    assert back.status_code == 200
    assert claims(api)["provider"] == "primary"
