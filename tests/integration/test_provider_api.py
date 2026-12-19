"""The presenter's fallback model: the switch, and which graph each conversation runs on."""

from datetime import UTC, datetime
from pathlib import Path

import jwt
from fastapi.testclient import TestClient

from expense_compliance.auth.tokens import read_token
from tests.integration.fakes_auth import (
    PRESENTER_PASSWORD,
    SECRET,
    api_client,
    both_users,
    log_in,
)
from tests.integration.test_api import events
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
    return api_client(primary.app, primary.repo, both_users(), web_dist=tmp_path / "none", **extra)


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
