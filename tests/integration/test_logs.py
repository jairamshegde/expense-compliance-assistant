"""JSON log lines and the request id."""

import json
import logging
from collections.abc import Iterator
from io import StringIO
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from expense_compliance.core.logs import JsonFormatter
from tests.integration.fakes_auth import api_client, log_in
from tests.integration.test_api import DINNER, call
from tests.integration.test_supervisor import App, ScriptedRouter, plan


@pytest.fixture
def lines() -> Iterator[StringIO]:
    out = StringIO()
    handler = logging.StreamHandler(out)
    handler.setFormatter(JsonFormatter())
    logging.getLogger().addHandler(handler)
    yield out
    logging.getLogger().removeHandler(handler)


def parsed(out: StringIO) -> list[dict[str, Any]]:
    return [json.loads(line) for line in out.getvalue().splitlines()]


def test_a_tool_failure_log_carries_the_response_request_id(
    tmp_path: Path, lines: StringIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = App(
        tmp_path,
        ScriptedRouter(plan("expense_agent")),
        [call("add_expense", DINNER, "c1"), AIMessage("I couldn't save it.")],
    )
    api = log_in(api_client(app.app, app.repo))

    def broken(draft: Any) -> Any:
        raise ConnectionError("refused")

    monkeypatch.setattr(app.repo, "add", broken)

    # A client can't choose the id.
    response = api.post(
        "/api/v1/chat", json={"message": "Add 72"}, headers={"X-Request-Id": "forged"}
    )

    [line] = [e for e in parsed(lines) if e["message"] == "Tool add_expense failed"]
    assert line["request_id"] == response.headers["x-request-id"] != "forged"
    assert line["level"] == "ERROR"
    assert line["logger"] == "expense_compliance.agents.expense.graph"
    assert "ConnectionError: refused" in line["exception"]


def test_each_request_gets_its_own_id_and_an_unexpected_error_has_one(tmp_path: Path) -> None:
    app = App(tmp_path, ScriptedRouter(), [])
    api = log_in(api_client(app.app, app.repo))
    first, second = api.get("/health"), api.get("/health")
    assert first.headers["x-request-id"] != second.headers["x-request-id"]

    def broken(sid: str) -> Any:
        raise ConnectionError("refused")

    api.app.state.expenses_for = broken  # type: ignore[attr-defined]
    quiet = TestClient(
        api.app, base_url="https://testserver", raise_server_exceptions=False, cookies=api.cookies
    )

    failed = quiet.get("/api/v1/me")

    assert failed.status_code == 500
    assert failed.headers["x-request-id"]
    assert failed.json() == {"detail": "Something went wrong. Please try again."}


def test_a_line_outside_a_request_has_no_id(lines: StringIO) -> None:
    logging.getLogger("startup").warning("Ready on %s", 8000)

    [line] = parsed(lines)
    assert line.pop("time").endswith("+00:00")
    assert line == {"level": "WARNING", "logger": "startup", "message": "Ready on 8000"}
