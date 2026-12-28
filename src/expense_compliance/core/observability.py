"""Tracing through OpenInference: to Arize AX when its keys are set, else to Phoenix when
PHOENIX_COLLECTOR_ENDPOINT is set, else off (ADR-0008)."""

import json
from contextlib import AbstractContextManager
from typing import Any

from openinference.instrumentation import (
    TracerProvider,
    get_attributes_from_context,
    using_attributes,
)
from openinference.instrumentation.langchain import LangChainInstrumentor, get_current_span
from opentelemetry import trace
from opentelemetry.trace import Span, Tracer
from phoenix.otel import register

from expense_compliance.core.config import Settings

PROJECT_NAME = "expense-compliance"
ARIZE_ENDPOINT = "https://otlp.arize.com/v1/traces"


def setup_tracing(settings: Settings) -> TracerProvider | None:
    """Trace every LangChain and LangGraph run. Returns None when tracing is off. Spans are sent
    in batches: call `shutdown` on the provider to send the waiting ones before a process ends."""
    if settings.arize_space_id and settings.arize_api_key:
        endpoint = ARIZE_ENDPOINT
        headers = {
            "authorization": settings.arize_api_key,
            "arize-space-id": settings.arize_space_id,
        }
    elif settings.phoenix_endpoint:
        endpoint, headers = settings.phoenix_endpoint, None
    else:
        return None
    provider = register(
        endpoint=endpoint,
        headers=headers,
        project_name=PROJECT_NAME,
        batch=True,
        verbose=False,
    )
    LangChainInstrumentor().instrument(tracer_provider=provider)
    return provider


def trace_run(thread_id: str, *, account: str, tier: str, sid: str) -> AbstractContextManager[Any]:
    """Every span started inside carries whose run it is. Does nothing when tracing is off."""
    metadata = {"account": account, "tier": tier, "sid": sid, "thread_id": thread_id}
    return using_attributes(session_id=thread_id, user_id=account, metadata=metadata)


def start_span(tracer: Tracer, name: str) -> AbstractContextManager[Span]:
    """A span of our own, under the graph node that runs it. LangChain's spans are never the
    current span, so without this the first one of ours would start a trace of its own."""
    nested = trace.get_current_span().get_span_context().is_valid
    # Asked only while tracing is on: the lookup prints a warning when it is off.
    tracing = LangChainInstrumentor().is_instrumented_by_opentelemetry
    node = get_current_span() if tracing and not nested else None
    context = trace.set_span_in_context(node) if node else None
    return tracer.start_as_current_span(name, context=context)


def span_metadata(meta: dict[str, Any]) -> str:
    """The `metadata` value for a span of our own. Setting it replaces what the span got from
    `trace_run`, so that is included."""
    run = dict(get_attributes_from_context()).get("metadata")
    return json.dumps({**(json.loads(str(run)) if run else {}), **meta})
