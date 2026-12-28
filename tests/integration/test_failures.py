"""What the user sees, and what the conversation keeps, when a run breaks."""

import time
from collections.abc import Iterator, Sequence
from functools import partial
from pathlib import Path
from typing import Any

import anyio
import httpx
import openai
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langchain_core.outputs import ChatGenerationChunk

from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.agents.policy.workflow import PolicyReply
from expense_compliance.auth.models import CurrentUser
from expense_compliance.conversations.service import is_pending
from expense_compliance.conversations.sse import (
    ERROR_MESSAGE,
    STEP_LIMIT_MESSAGE,
    UNAVAILABLE_MESSAGE,
    stream_response,
)
from expense_compliance.orchestration.supervisor import App as Graph
from tests.integration.fakes import FakeToolModel
from tests.integration.fakes_auth import api_client, log_in
from tests.integration.test_api import DINNER, call, client, events, names
from tests.integration.test_supervisor import App, FakePolicyAgent, ScriptedRouter, plan

REQUEST = httpx.Request("POST", "https://provider.test")
DOWN = openai.APIConnectionError(request=REQUEST)
SAVED = (
    "Saved: $72.00 for dinner. I couldn't finish the reply, but this is done. "
    "You don't need to ask for it again."
)
DELETED = SAVED.replace("Saved", "Deleted")


def error(response: Any) -> str:
    return str(dict(events(response))["error"]["message"])


def messages(api: TestClient, thread_id: str) -> list[dict[str, str]]:
    found: list[dict[str, str]] = api.get(f"/api/v1/threads/{thread_id}").json()["messages"]
    return found


@pytest.mark.parametrize(
    "failure",
    [
        DOWN,
        openai.APITimeoutError(request=REQUEST),
        openai.RateLimitError("busy", response=httpx.Response(429, request=REQUEST), body=None),
        openai.InternalServerError(
            "down", response=httpx.Response(503, request=REQUEST), body=None
        ),
    ],
)
def test_provider_down_at_the_router_says_so(tmp_path: Path, failure: Exception) -> None:
    api = client(tmp_path, ScriptedRouter(failure), [])

    response = api.post("/api/v1/chat", json={"message": "Add 4 for coffee"})

    assert names(response) == ["error", "done"]
    assert error(response) == UNAVAILABLE_MESSAGE


def test_a_refused_request_is_not_called_an_outage(tmp_path: Path) -> None:
    refused = openai.AuthenticationError(
        "bad key", response=httpx.Response(401, request=REQUEST), body=None
    )
    api = client(tmp_path, ScriptedRouter(refused), [])

    assert error(api.post("/api/v1/chat", json={"message": "hi"})) == ERROR_MESSAGE


def test_failure_after_a_save_keeps_it_and_says_so(tmp_path: Path) -> None:
    app = App(
        tmp_path,
        ScriptedRouter(plan("expense_agent"), plan(reply="You're welcome.")),
        [call("add_expense", DINNER, "c1")],  # No reply left, so the next model call raises.
    )
    api = log_in(api_client(app.app, app.repo))

    response = api.post("/api/v1/chat", json={"message": "Add 72 for dinner"})

    thread_id = response.headers["x-thread-id"]
    assert names(response) == ["route", "tool_call", "tool_result", "error", "done"]
    assert error(response) == SAVED
    assert len(app.repo.for_employee("E1001")) == 1
    api.post("/api/v1/chat", json={"thread_id": thread_id, "message": "Thanks"})
    assert messages(api, thread_id) == [
        {"role": "user", "text": "Add 72 for dinner"},
        {"role": "assistant", "text": SAVED},
        {"role": "user", "text": "Thanks"},
        {"role": "assistant", "text": "You're welcome."},
    ]


def test_an_earlier_turns_save_is_not_reported_again(tmp_path: Path) -> None:
    api = client(
        tmp_path,
        ScriptedRouter(plan("expense_agent"), plan("expense_agent")),
        [call("add_expense", DINNER, "c1"), AIMessage("Saved.")],
    )
    first = api.post("/api/v1/chat", json={"message": "Add 72 for dinner"})
    thread_id = first.headers["x-thread-id"]

    second = api.post("/api/v1/chat", json={"thread_id": thread_id, "message": "My total?"})

    assert error(second) == ERROR_MESSAGE


class PolicyAgentDown(FakePolicyAgent):
    def __call__(self, messages: Sequence[AnyMessage]) -> PolicyReply:
        raise DOWN


def test_failure_of_a_later_agent_still_reports_the_save(tmp_path: Path) -> None:
    app = App(
        tmp_path,
        ScriptedRouter(plan("expense_agent", "policy_agent")),
        [call("add_expense", DINNER, "c1"), AIMessage("Added it.")],
        policy=PolicyAgentDown(),
    )
    api = log_in(api_client(app.app, app.repo))

    response = api.post("/api/v1/chat", json={"message": "Add 72 for dinner. Is wine allowed?"})

    assert error(response) == SAVED


def paused_delete(tmp_path: Path) -> tuple[TestClient, str]:
    """A conversation waiting for approval, whose model fails after the decision."""
    api = client(
        tmp_path,
        ScriptedRouter(plan("expense_agent"), plan("expense_agent"), plan(reply="Hi.")),
        [
            call("add_expense", DINNER, "c1"),
            AIMessage("Saved."),
            call("delete_expenses", {"expense_ids": [1]}, "c2"),
        ],
    )
    first = api.post("/api/v1/chat", json={"message": "Add 72 for dinner"})
    thread_id = first.headers["x-thread-id"]
    api.post("/api/v1/chat", json={"thread_id": thread_id, "message": "Delete it"})
    return api, thread_id


@pytest.mark.parametrize(
    ("decision", "expected"),
    [("approve", DELETED), ("reject", "I couldn't finish the reply. No expenses were changed.")],
)
def test_failure_after_a_decision_closes_the_approval(
    tmp_path: Path, decision: str, expected: str
) -> None:
    api, thread_id = paused_delete(tmp_path)

    resumed = api.post("/api/v1/resume", json={"thread_id": thread_id, "decision": decision})

    assert error(resumed) == expected
    assert messages(api, thread_id)[-1]["text"] == expected
    assert api.get(f"/api/v1/threads/{thread_id}").json()["interrupt"] is None
    again = api.post("/api/v1/chat", json={"thread_id": thread_id, "message": "Hello"})
    assert names(again) == ["token", "done"]


def test_step_limit_gives_a_clear_message(tmp_path: Path) -> None:
    listing = [call("list_expenses", {}, f"c{i}") for i in range(20)]
    api = client(tmp_path, ScriptedRouter(plan("expense_agent")), listing)

    response = api.post("/api/v1/chat", json={"message": "Do many things"})

    assert error(response) == STEP_LIMIT_MESSAGE


# Disconnects


class SlowAfterScript(FakeToolModel):
    """Replays its replies, then takes a second to answer."""

    def _stream(self, *args: Any, **kwargs: Any) -> Iterator[ChatGenerationChunk]:
        try:
            yield from super()._stream(*args, **kwargs)
        except (StopIteration, RuntimeError):
            time.sleep(1)


async def read_until(
    graph: Graph, context: AgentContext, last_event: str, *, hang_up_in_read: bool
) -> None:
    """Reads the stream and disconnects after `last_event`: while the server waits for the
    model, or while it sends."""
    user = CurrentUser(1, "demo", "demo", "E1001", "s1")
    run_input = {"messages": [HumanMessage("Add 72 for dinner")]}
    body: Any = stream_response(graph, run_input, "t1", context, user).body_iterator
    with anyio.CancelScope() as scope:
        async for chunk in body:
            if f"event: {last_event}\n" in chunk:
                if not hang_up_in_read:
                    break
                scope.deadline = anyio.current_time() + 0.2
    await body.aclose()


@pytest.mark.parametrize("hang_up_in_read", [True, False])
def test_disconnect_after_a_save_records_it(tmp_path: Path, hang_up_in_read: bool) -> None:
    app = App(
        tmp_path,
        ScriptedRouter(plan("expense_agent")),
        [call("add_expense", DINNER, "c1")],
        model=SlowAfterScript,
    )

    anyio.run(
        partial(read_until, hang_up_in_read=hang_up_in_read), app.app, app.context, "tool_result"
    )

    state = anyio.run(app.app.aget_state, app.config)
    assert [m.text for m in state.values["messages"]] == ["Add 72 for dinner", SAVED]
    assert len(app.repo.for_employee("E1001")) == 1


def test_disconnect_at_an_approval_keeps_it_waiting(tmp_path: Path) -> None:
    delete = call("delete_expenses", {"expense_ids": [1]}, "c2")
    app = App(
        tmp_path, ScriptedRouter(plan("expense_agent")), [call("add_expense", DINNER, "c1"), delete]
    )

    anyio.run(partial(read_until, hang_up_in_read=False), app.app, app.context, "interrupt")

    assert anyio.run(is_pending, app.app, "t1")
