"""Web app. Replies stream as Server-Sent Events; see `conversations/events.py` for the types.

    uvicorn expense_compliance.api.main:create_app --factory

Each feature module brings its own router, mounted under `/api/v1`. `/health` stays at the root
for hosting health checks. Until authentication (roadmap M3.4), every request acts for the
configured employee, and conversations and their titles live in memory, so a restart loses them.
When `web/dist` exists, the built web client is served at `/`.
"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.memory import InMemorySaver

from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.conversations.router import router as conversations_router
from expense_compliance.core.config import ROOT, get_settings
from expense_compliance.core.observability import setup_tracing
from expense_compliance.employees.router import router as employees_router
from expense_compliance.orchestration.supervisor import App
from expense_compliance.wiring import build_from_settings, seed_if_missing

API_PREFIX = "/api/v1"
WEB_DIST = ROOT / "web" / "dist"


def create_app(
    graph: App | None = None,
    context: AgentContext | None = None,
    model: str | None = None,
    web_dist: Path = WEB_DIST,
) -> FastAPI:
    """The web app. Tests pass a graph and context; otherwise they are built from settings."""
    if graph is None or context is None:
        settings = get_settings()
        setup_tracing(settings)
        seed_if_missing(settings.expenses_file)
        graph, context = build_from_settings(settings, InMemorySaver())
        model = settings.model
    api = FastAPI(title="Halden & Co expense assistant")
    api.state.graph = graph
    api.state.context = context
    api.state.model = model
    api.state.titles = {}

    @api.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    api.include_router(conversations_router, prefix=API_PREFIX)
    api.include_router(employees_router, prefix=API_PREFIX)
    if web_dist.is_dir():
        # After the API routes, so they take precedence.
        api.mount("/", StaticFiles(directory=web_dist, html=True), name="web")
    return api
