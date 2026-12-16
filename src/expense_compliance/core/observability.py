"""Tracing to Phoenix through OpenInference. Off unless PHOENIX_COLLECTOR_ENDPOINT is set."""

from openinference.instrumentation.langchain import LangChainInstrumentor
from phoenix.otel import register

from expense_compliance.core.config import Settings

PROJECT_NAME = "expense-compliance"


def setup_tracing(settings: Settings) -> bool:
    """Trace every LangChain and LangGraph run. Returns whether tracing is on."""
    if not settings.phoenix_endpoint:
        return False
    provider = register(
        endpoint=settings.phoenix_endpoint,
        project_name=PROJECT_NAME,
        batch=True,
        verbose=False,
    )
    LangChainInstrumentor().instrument(tracer_provider=provider)
    return True
