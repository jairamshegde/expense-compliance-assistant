"""Web app. Replies stream as Server-Sent Events; see `conversations/events.py` for the types.

    uvicorn expense_compliance.api.main:create_app --factory

Each feature module brings its own router, mounted under `/api/v1`. `/health` stays at the root
for hosting health checks. With `DATABASE_URL` set, expenses, conversations and their titles
live in Postgres and survive a restart; without it, expenses use the JSON file and conversations
live in memory. Until authentication (roadmap M3.4), every request acts for the configured
employee. When `web/dist` exists, the built web client is served at `/`.
"""

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from expense_compliance.agents.expense.state import AgentContext
from expense_compliance.conversations.router import router as conversations_router
from expense_compliance.conversations.store import MemoryThreadStore, ThreadStore
from expense_compliance.core.config import ROOT, Settings, get_settings
from expense_compliance.core.observability import setup_tracing
from expense_compliance.employees.router import router as employees_router
from expense_compliance.orchestration.supervisor import App
from expense_compliance.wiring import build_from_settings, make_storage

API_PREFIX = "/api/v1"
WEB_DIST = ROOT / "web" / "dist"

# Uvicorn's own logger, so the line shows with uvicorn's default log settings.
logger = logging.getLogger("uvicorn.error")


def create_app(
    graph: App | None = None,
    context: AgentContext | None = None,
    model: str | None = None,
    web_dist: Path = WEB_DIST,
    threads: ThreadStore | None = None,
) -> FastAPI:
    """The web app. Tests pass a graph and context; otherwise they are built from settings."""
    if graph is not None and context is not None:
        api = FastAPI(title="Plyvant expense assistant")
        api.state.graph = graph
        api.state.context = context
        api.state.threads = threads or MemoryThreadStore()
        api.state.model = model
    else:
        settings = get_settings()
        setup_tracing(settings)
        api = FastAPI(title="Plyvant expense assistant", lifespan=_lifespan(settings))
        api.state.model = settings.model

    @api.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    api.include_router(conversations_router, prefix=API_PREFIX)
    api.include_router(employees_router, prefix=API_PREFIX)
    if web_dist.is_dir():
        # After the API routes, so they take precedence.
        api.mount("/", StaticFiles(directory=web_dist, html=True), name="web")
    return api


def _lifespan(settings: Settings) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    """Opens the stores at startup and closes them at shutdown.

    The graph is built here, inside the server's event loop, because the Postgres checkpointer
    keeps the loop it was made in.
    """

    @asynccontextmanager
    async def lifespan(api: FastAPI) -> AsyncIterator[None]:
        storage = make_storage(settings)
        logger.info("Storage: %s", storage.description)
        await storage.open()
        try:
            api.state.graph, api.state.context = build_from_settings(
                settings, storage.checkpointer, storage.repo
            )
            api.state.threads = storage.threads
            yield
        finally:
            await storage.close()

    return lifespan
