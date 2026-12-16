from dataclasses import replace
from typing import Any

import pytest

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


def test_tracing_is_off_without_an_endpoint(recorder: Recorder) -> None:
    assert observability.setup_tracing(settings(None)) is False
    assert recorder.register_kwargs is None
    assert recorder.instrumented_with is None


def test_tracing_sends_to_the_endpoint_under_the_project_name(recorder: Recorder) -> None:
    endpoint = "http://localhost:6006/v1/traces"

    assert observability.setup_tracing(settings(endpoint)) is True
    assert recorder.register_kwargs is not None
    assert recorder.register_kwargs["endpoint"] == endpoint
    assert recorder.register_kwargs["project_name"] == "expense-compliance"
    assert recorder.instrumented_with is recorder.provider
