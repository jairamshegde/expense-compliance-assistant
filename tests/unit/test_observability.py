import json
from dataclasses import replace
from typing import Any

import pytest
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.runnables import RunnableLambda
from opentelemetry import trace

from expense_compliance.core import observability
from expense_compliance.core.config import Settings
from tests.unit.test_llm import OPENAI


class Recorder:
    def __init__(self) -> None:
        self.provider = object()
        self.register_kwargs: dict[str, Any] | None = None
        self.instrumented_with: Any = None


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    rec = Recorder()

    def register(**kwargs: Any) -> object:
        rec.register_kwargs = kwargs
        return rec.provider

    class Instrumentor:
        def instrument(self, tracer_provider: Any) -> None:
            rec.instrumented_with = tracer_provider

    monkeypatch.setattr(observability, "register", register)
    monkeypatch.setattr(observability, "LangChainInstrumentor", Instrumentor)
    return rec


def settings(endpoint: str | None) -> Settings:
    return replace(OPENAI, phoenix_endpoint=endpoint)


def test_tracing_is_off_without_a_destination(recorder: Recorder) -> None:
    assert observability.setup_tracing(settings(None)) is None
    assert recorder.register_kwargs is None
    assert recorder.instrumented_with is None


def test_tracing_sends_to_the_endpoint_under_the_project_name(recorder: Recorder) -> None:
    endpoint = "http://localhost:6006/v1/traces"

    assert observability.setup_tracing(settings(endpoint)) is recorder.provider
    assert recorder.register_kwargs is not None
    assert recorder.register_kwargs["endpoint"] == endpoint
    assert recorder.register_kwargs["project_name"] == "expense-compliance"
    assert recorder.instrumented_with is recorder.provider


def test_arize_keys_send_traces_to_ax_instead_of_phoenix(recorder: Recorder) -> None:
    ax = replace(
        settings("http://localhost:6006/v1/traces"), arize_space_id="space", arize_api_key="key"
    )

    assert observability.setup_tracing(ax) is recorder.provider
    assert recorder.register_kwargs is not None
    assert recorder.register_kwargs["endpoint"] == "https://otlp.arize.com/v1/traces"
    assert recorder.register_kwargs["headers"] == {
        "authorization": "key",
        "arize-space-id": "space",
    }
    assert recorder.register_kwargs["project_name"] == "expense-compliance"


def test_span_metadata_keeps_the_runs_attributes() -> None:
    with observability.trace_run("t1", account="demo", tier="demo", sid="s1"):
        inside = json.loads(observability.span_metadata({"outcome": "answered"}))
    outside = json.loads(observability.span_metadata({"outcome": "answered"}))

    assert inside == {
        "account": "demo",
        "tier": "demo",
        "sid": "s1",
        "thread_id": "t1",
        "outcome": "answered",
    }
    assert outside == {"outcome": "answered"}


def test_start_span_is_silent_when_tracing_is_off(capsys: pytest.CaptureFixture[str]) -> None:
    def node(_: str) -> str:
        with observability.start_span(trace.get_tracer("test"), "step"):
            return "done"

    # Inside another runnable, so there is a LangChain parent run to look up.
    outer = RunnableLambda(lambda text: RunnableLambda(node).invoke(text))

    assert outer.invoke("hi", {"callbacks": [BaseCallbackHandler()]}) == "done"
    assert capsys.readouterr().out == ""
