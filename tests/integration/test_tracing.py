"""Spans of real API runs: who they belong to, and no credentials in them."""

import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Barrier
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver
from openinference.instrumentation import TracerProvider
from openinference.instrumentation.langchain import LangChainInstrumentor
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from expense_compliance.agents.policy import workflow
from expense_compliance.agents.policy.workflow import Retrieval
from expense_compliance.auth.tokens import read_token
from expense_compliance.orchestration.supervisor import build_app
from expense_compliance.retrieval import search
from expense_compliance.retrieval.chunking import section_chunks
from expense_compliance.retrieval.search import Index
from tests.integration.fakes import FakeToolModel
from tests.integration.fakes_auth import (
    DEMO_PASSWORD,
    PRESENTER_PASSWORD,
    SECRET,
    api_client,
    both_users,
    log_in,
)
from tests.integration.test_api import DINNER, call, names
from tests.integration.test_supervisor import App, ScriptedRouter, plan
from tests.unit.test_llm import OPENAI
from tests.unit.test_policy_agent import POLICY, FakeAnswerModel, agent


@pytest.fixture
def spans(monkeypatch: pytest.MonkeyPatch) -> Iterator[InMemorySpanExporter]:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    # The global provider, as in the deployed service: libraries that trace by themselves use it.
    monkeypatch.setattr(trace, "_TRACER_PROVIDER", provider)
    LangChainInstrumentor().instrument(tracer_provider=provider)
    yield exporter
    LangChainInstrumentor().uninstrument()


def owner(span: ReadableSpan) -> tuple[Any, ...]:
    attrs = span.attributes or {}
    meta = json.loads(str(attrs["metadata"]))
    assert attrs["session.id"] == meta["thread_id"]
    return meta["account"], meta["tier"], meta["sid"], meta["thread_id"]


def sid(api: TestClient) -> str:
    return str(read_token(api.cookies["session"], SECRET)["sid"])


def test_every_span_of_a_chat_and_its_resume_names_the_session(
    tmp_path: Path, spans: InMemorySpanExporter
) -> None:
    app = App(
        tmp_path,
        ScriptedRouter(plan("expense_agent"), plan("expense_agent")),
        [
            call("add_expense", DINNER, "c1"),
            AIMessage("Saved."),
            call("delete_expenses", {"expense_ids": [1]}, "c2"),
            AIMessage("Kept."),
        ],
    )
    api = log_in(api_client(app.app, app.repo, web_dist=tmp_path / "none"))
    thread_id = api.post("/api/v1/chat", json={"message": "Add 72"}).headers["x-thread-id"]
    paused = api.post("/api/v1/chat", json={"thread_id": thread_id, "message": "Delete it"})
    assert "interrupt" in names(paused)

    before = len(spans.get_finished_spans())
    api.post("/api/v1/resume", json={"thread_id": thread_id, "decision": "reject"})

    finished = spans.get_finished_spans()
    assert len(finished) > before
    assert {"supervisor", "expense_agent", "add_expense", "FakeToolModel"} <= {
        s.name for s in finished
    }
    assert {owner(s) for s in finished} == {("demo", "demo", sid(api), thread_id)}


def test_sessions_running_together_keep_their_own_spans(
    tmp_path: Path, spans: InMemorySpanExporter
) -> None:
    together = Barrier(2, timeout=10)  # Both runs are inside the router at the same time.

    class WaitingRouter(ScriptedRouter):
        def __call__(self, prompt: Any) -> dict[str, Any]:
            together.wait()
            return super().__call__(prompt)

    app = App(tmp_path, WaitingRouter(plan(reply="Hi."), plan(reply="Hi.")), [])
    demo = api_client(app.app, app.repo, both_users(), web_dist=tmp_path / "none")
    presenter = TestClient(demo.app, base_url="https://testserver")
    log_in(demo)
    log_in(presenter, "presenter", PRESENTER_PASSWORD)

    def chat(api: TestClient) -> str:
        return str(api.post("/api/v1/chat", json={"message": "hello"}).headers["x-thread-id"])

    with ThreadPoolExecutor(2) as pool:
        demo_thread, presenter_thread = pool.map(chat, [demo, presenter])

    finished = spans.get_finished_spans()
    assert {owner(s) for s in finished} == {
        ("demo", "demo", sid(demo), demo_thread),
        ("presenter", "presenter", sid(presenter), presenter_thread),
    }
    by_trace: dict[int, set[str]] = {}
    for span in finished:
        assert span.context is not None
        by_trace.setdefault(span.context.trace_id, set()).add(owner(span)[0])
    assert sorted(by_trace.values(), key=str) == [{"demo"}, {"presenter"}]


def test_spans_hold_no_credentials(tmp_path: Path, spans: InMemorySpanExporter) -> None:
    app = App(tmp_path, ScriptedRouter(plan(reply="Hi.")), [])
    api = log_in(api_client(app.app, app.repo, web_dist=tmp_path / "none"))
    api.post("/api/v1/chat", json={"message": "hello"})

    recorded = "".join(s.to_json() for s in spans.get_finished_spans())

    assert "hello" in recorded
    for secret in (DEMO_PASSWORD, SECRET, api.cookies["session"]):
        assert secret not in recorded


def test_a_policy_question_is_one_trace(
    tmp_path: Path, spans: InMemorySpanExporter, monkeypatch: pytest.MonkeyPatch
) -> None:
    for module in (workflow, search):
        monkeypatch.setattr(module, "tracer", trace.get_tracer_provider().get_tracer("test"))
    index = Index(section_chunks(POLICY), DeterministicFakeEmbedding(size=8))
    context = Retrieval(index, RunnableLambda(lambda _: AIMessage("")), "bm25", reranker=None)
    graph = build_app(
        FakeToolModel(messages=iter([])),
        RunnableLambda(ScriptedRouter(plan("policy_agent"))),
        InMemorySaver(),
        agent(FakeAnswerModel("Up to 60.", ["3.1"]), context),
    )
    repo = App(tmp_path, ScriptedRouter(), []).repo
    api = log_in(api_client(graph, repo, web_dist=tmp_path / "none"))

    api.post("/api/v1/chat", json={"message": "What is the dinner limit?"})

    finished = spans.get_finished_spans()
    names_by_id = {s.context.span_id: s.name for s in finished if s.context}
    parents = {s.name: names_by_id[s.parent.span_id] if s.parent else None for s in finished}
    assert [name for name, parent in parents.items() if parent is None] == ["LangGraph"]
    assert parents["policy_answer"] == "policy_agent"
    assert parents["retrieve"] == "policy_answer"
    assert len({owner(s) for s in finished}) == 1


def test_requests_without_an_agent_run_make_no_spans(
    tmp_path: Path, spans: InMemorySpanExporter
) -> None:
    app = App(tmp_path, ScriptedRouter(), [])
    api = log_in(api_client(app.app, app.repo, web_dist=tmp_path / "none"))

    api.get("/health")
    api.get("/api/v1/me")

    assert [s.name for s in spans.get_finished_spans()] == []


def test_shutdown_sends_the_waiting_spans(
    monkeypatch: pytest.MonkeyPatch, spans: InMemorySpanExporter
) -> None:
    from expense_compliance.api import main

    events: list[str] = []

    class Storage:
        description = "fake"
        checkpointer = expenses_for = approvals_for = users = sandboxes = usage = threads = None

        async def open(self) -> None:
            events.append("open")

        async def close(self) -> None:
            events.append("close")

    class Provider:
        def shutdown(self) -> None:
            events.append("spans sent")

    monkeypatch.setattr(main, "get_settings", lambda: replace(OPENAI, jwt_secret=SECRET))
    monkeypatch.setattr(main, "make_storage", lambda settings: Storage())
    monkeypatch.setattr(main, "build_graphs", lambda settings, checkpointer: {})
    monkeypatch.setattr(main, "setup_tracing", lambda settings: Provider())

    with TestClient(main.create_app()) as api:
        assert events == ["open"]
        assert api.get("/health").status_code == 200

    assert events == ["open", "close", "spans sent"]
    assert [s.name for s in spans.get_finished_spans()] == []
