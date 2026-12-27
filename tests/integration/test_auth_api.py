"""Login, logout and the session cookie on every API route."""

import dataclasses
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from expense_compliance.auth.tokens import issue_token, read_token
from tests.integration.fakes_auth import (
    DEMO_PASSWORD,
    PRESENTER_PASSWORD,
    SECRET,
    MemorySandboxStore,
    MemoryUserStore,
    api_client,
    both_users,
    demo_users,
    log_in,
)
from tests.integration.test_api import DINNER, call
from tests.integration.test_supervisor import App, ScriptedRouter, plan

WRONG = "Wrong username or password."
LOG_IN = "Log in to continue."


def setup(
    tmp_path: Path, users: MemoryUserStore | None = None, replies: list[AIMessage] | None = None
) -> tuple[TestClient, MemoryUserStore]:
    users = users or demo_users()
    app = App(tmp_path, ScriptedRouter(plan("expense_agent")), replies or [])
    return api_client(app.app, app.repo, users, web_dist=tmp_path / "none"), users


def login(api: TestClient, password: str = DEMO_PASSWORD, username: str = "demo") -> int:
    response = api.post("/api/v1/auth/login", json={"username": username, "password": password})
    return response.status_code


def test_login_sets_a_secure_http_only_cookie(tmp_path: Path) -> None:
    api, _ = setup(tmp_path)

    response = api.post("/api/v1/auth/login", json={"username": "demo", "password": DEMO_PASSWORD})

    assert response.status_code == 200
    assert response.json() == {"username": "demo", "tier": "demo", "employee_id": "E1001"}
    cookie = response.headers["set-cookie"]
    for part in ("session=", "HttpOnly", "Secure", "SameSite=lax", "Max-Age=3600", "Path=/"):
        assert part in cookie


def test_wrong_password_is_401(tmp_path: Path) -> None:
    api, _ = setup(tmp_path)

    response = api.post("/api/v1/auth/login", json={"username": "demo", "password": "nope"})

    assert response.status_code == 401
    assert response.json()["detail"] == WRONG


def test_unknown_user_gets_the_same_message(tmp_path: Path) -> None:
    api, _ = setup(tmp_path)

    response = api.post("/api/v1/auth/login", json={"username": "nobody", "password": "nope"})

    assert response.status_code == 401
    assert response.json()["detail"] == WRONG


def test_routes_need_a_login(tmp_path: Path) -> None:
    api, _ = setup(tmp_path)

    for response in (
        api.get("/api/v1/me"),
        api.get("/api/v1/threads"),
        api.post("/api/v1/chat", json={"message": "hi"}),
    ):
        assert response.status_code == 401
        assert response.json()["detail"] == LOG_IN


def test_garbage_cookie_is_401(tmp_path: Path) -> None:
    api, _ = setup(tmp_path)
    api.cookies.set("session", "abc")

    assert api.get("/api/v1/me").status_code == 401


def test_expired_token_is_401(tmp_path: Path) -> None:
    api, users = setup(tmp_path)
    user = users.users[1]
    api.cookies.set(
        "session", issue_token(user, "sid-1", SECRET, datetime.now(UTC) - timedelta(hours=2))
    )

    assert api.get("/api/v1/me").status_code == 401


def test_stale_version_is_401(tmp_path: Path) -> None:
    api, users = setup(tmp_path)
    log_in(api)
    assert api.get("/api/v1/me").status_code == 200

    users.users[1] = dataclasses.replace(users.users[1], token_version=1)

    assert api.get("/api/v1/me").status_code == 401


def test_deleted_user_is_401(tmp_path: Path) -> None:
    api, users = setup(tmp_path)
    log_in(api)

    del users.users[1]

    assert api.get("/api/v1/me").status_code == 401


def test_failed_login_limit_is_per_ip(tmp_path: Path) -> None:
    api, _ = setup(tmp_path)
    for _ in range(10):
        assert login(api, "wrong") == 401

    blocked = api.post("/api/v1/auth/login", json={"username": "demo", "password": DEMO_PASSWORD})

    assert blocked.status_code == 429
    assert blocked.json()["detail"] == "Too many failed logins. Try again in 15 minutes."
    other = TestClient(api.app, base_url="https://testserver", client=("10.0.0.2", 50000))
    assert login(other) == 200


def test_logout_clears_the_cookie(tmp_path: Path) -> None:
    api, _ = setup(tmp_path)
    log_in(api)

    assert api.post("/api/v1/auth/logout").status_code == 204

    assert api.get("/api/v1/me").status_code == 401


def test_employee_id_in_body_is_ignored(tmp_path: Path) -> None:
    app = App(
        tmp_path,
        ScriptedRouter(plan("expense_agent")),
        [call("add_expense", DINNER, "c1"), AIMessage("Saved.")],
    )
    api = log_in(api_client(app.app, app.repo, web_dist=tmp_path / "none"))

    response = api.post(
        "/api/v1/chat", json={"message": "Add 72 for dinner", "employee_id": "E1002"}
    )

    assert response.status_code == 200
    assert [e.employee_id for e in app.repo.for_employee("E1001")] == ["E1001"]
    assert app.repo.for_employee("E1002") == []


def test_me_shows_username_and_tier(tmp_path: Path) -> None:
    api, _ = setup(tmp_path)
    log_in(api)

    me = api.get("/api/v1/me").json()

    assert (me["username"], me["tier"], me["employee_id"]) == ("demo", "demo", "E1001")


def test_login_creates_a_sandbox(tmp_path: Path) -> None:
    app = App(tmp_path, ScriptedRouter(), [])
    sandboxes = MemorySandboxStore()
    api = api_client(app.app, app.repo, sandboxes=sandboxes, web_dist=tmp_path / "none")

    first = read_token(log_in(api).cookies["session"], SECRET)["sid"]
    second = read_token(log_in(api).cookies["session"], SECRET)["sid"]

    assert [user for user, _ in sandboxes.created] == [1, 1]
    ip_hash = sandboxes.created[0][1]
    assert len(ip_hash) == 64 and "testclient" not in ip_hash
    assert first != second


# Presenter workspace and employee switch


def two_accounts(tmp_path: Path) -> tuple[TestClient, MemorySandboxStore]:
    app = App(tmp_path, ScriptedRouter(plan(reply="Hi.")), [])
    sandboxes = MemorySandboxStore()
    api = api_client(
        app.app, app.repo, both_users(), sandboxes=sandboxes, web_dist=tmp_path / "none"
    )
    return api, sandboxes


def test_presenter_login_reopens_the_latest_sandbox(tmp_path: Path) -> None:
    api, sandboxes = two_accounts(tmp_path)
    log_in(api)  # A demo sandbox is never the presenter's.
    log_in(api, "presenter", PRESENTER_PASSWORD)
    api.post("/api/v1/chat", json={"message": "hello"})
    api.post("/api/v1/auth/logout")

    log_in(api, "presenter", PRESENTER_PASSWORD)

    assert [t["title"] for t in api.get("/api/v1/threads").json()] == ["hello"]
    assert [user for user, _ in sandboxes.created] == [1, 2]


def test_demo_cannot_switch_employee(tmp_path: Path) -> None:
    api, _ = two_accounts(tmp_path)
    log_in(api)

    response = api.post("/api/v1/auth/employee", json={"employee_id": "E1003"})

    assert response.status_code == 403
    assert response.json()["detail"] == "Only the presenter account can switch employees."


def test_presenter_cannot_switch_to_another_employee(tmp_path: Path) -> None:
    api, _ = two_accounts(tmp_path)
    log_in(api, "presenter", PRESENTER_PASSWORD)

    response = api.post("/api/v1/auth/employee", json={"employee_id": "E1001"})

    assert response.status_code == 422
    assert response.json()["detail"] == "Choose one of: E1002, E1003."


def test_switch_keeps_the_sandbox_and_scopes_threads(tmp_path: Path) -> None:
    api, sandboxes = two_accounts(tmp_path)
    log_in(api, "presenter", PRESENTER_PASSWORD)
    sid = read_token(api.cookies["session"], SECRET)["sid"]
    api.post("/api/v1/chat", json={"message": "hello"})

    switched = api.post("/api/v1/auth/employee", json={"employee_id": "E1003"})

    assert switched.status_code == 200
    assert switched.json()["employee_id"] == "E1003"
    me = api.get("/api/v1/me").json()
    assert (me["employee_id"], me["name"]) == ("E1003", "Mei Lin")
    assert api.get("/api/v1/threads").json() == []
    assert read_token(api.cookies["session"], SECRET)["sid"] == sid
    assert len(sandboxes.created) == 1

    api.post("/api/v1/auth/employee", json={"employee_id": "E1002"})

    assert [t["title"] for t in api.get("/api/v1/threads").json()] == ["hello"]


def test_me_lists_employees_for_the_presenter_only(tmp_path: Path) -> None:
    api, _ = two_accounts(tmp_path)

    log_in(api)
    assert api.get("/api/v1/me").json()["employees"] == []

    log_in(api, "presenter", PRESENTER_PASSWORD)
    assert api.get("/api/v1/me").json()["employees"] == [
        {"employee_id": "E1002", "name": "Daniel Okafor"},
        {"employee_id": "E1003", "name": "Mei Lin"},
    ]


def behind_proxy(tmp_path: Path) -> TestClient:
    """Behind one trusted proxy, which appends the client's address to X-Forwarded-For."""
    app = App(tmp_path, ScriptedRouter(plan("expense_agent")), [])
    return api_client(app.app, app.repo, web_dist=tmp_path / "none", trusted_proxy_hops=1)


def login_via(api: TestClient, forwarded: str, password: str = DEMO_PASSWORD) -> int:
    response = api.post(
        "/api/v1/auth/login",
        json={"username": "demo", "password": password},
        headers={"X-Forwarded-For": forwarded},
    )
    return response.status_code


def test_failed_logins_count_the_proxy_address_not_the_spoofed_one(tmp_path: Path) -> None:
    api = behind_proxy(tmp_path)
    for i in range(10):
        assert login_via(api, f"{i}.0.0.1, 5.5.5.5", "wrong") == 401

    assert login_via(api, "9.9.9.9, 5.5.5.5") == 429


def test_failed_logins_from_another_proxy_address_are_separate(tmp_path: Path) -> None:
    api = behind_proxy(tmp_path)
    for i in range(10):
        assert login_via(api, f"{i}.0.0.1, 5.5.5.5", "wrong") == 401

    assert login_via(api, "9.9.9.9, 7.7.7.7") == 200
