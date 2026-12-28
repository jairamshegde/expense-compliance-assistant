"""Web app. Replies stream as Server-Sent Events; see `conversations/events.py` for the types.

    uvicorn expense_compliance.api.main:create_app --factory

Each feature module brings its own router, mounted under `/api/v1`. `/health` stays at the root
for hosting health checks. Users, expenses, conversations and their titles live in Postgres
(`DATABASE_URL`); the API does not start without it or without `JWT_SECRET`. Every `/api/v1`
route except login acts for the user in the signed session cookie, on that user's tier's graph. When `web/dist` exists, the
built web client is served at `/`.
"""

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.telemetry import TelemetryConfig
from openinference.instrumentation import TracerProvider

from expense_compliance.approvals.router import router as approvals_router
from expense_compliance.approvals.store import ApprovalLog
from expense_compliance.auth.limits import LoginAttempts
from expense_compliance.auth.router import router as auth_router
from expense_compliance.auth.store import UserStore
from expense_compliance.conversations.router import router as conversations_router
from expense_compliance.conversations.store import MemoryThreadStore, ThreadStore
from expense_compliance.core.config import ROOT, TIERS, Settings, get_settings, graph_key
from expense_compliance.core.logs import RequestIdMiddleware, setup_logging, unexpected_error
from expense_compliance.core.observability import setup_tracing
from expense_compliance.employees.router import router as employees_router
from expense_compliance.expenses.repository import ExpenseRepository
from expense_compliance.limits.running import RunningSessions
from expense_compliance.limits.store import UsageStore
from expense_compliance.orchestration.supervisor import App
from expense_compliance.sandboxes.router import router as sandboxes_router
from expense_compliance.sandboxes.store import SandboxStore
from expense_compliance.wiring import build_graphs, make_storage, require_jwt_secret

API_PREFIX = "/api/v1"
WEB_DIST = ROOT / "web" / "dist"
# FastAPI traces every request once a tracer provider is set. Only agent runs belong in the
# traces: health checks alone would use up the monthly span quota.
NO_REQUEST_SPANS: TelemetryConfig = {"tracing": False}

# Uvicorn's own logger: it shows info lines, the root logger shows warnings and up.
logger = logging.getLogger("uvicorn.error")


def create_app(
    graph: App | None = None,
    repo: ExpenseRepository | None = None,
    users: UserStore | None = None,
    sandboxes: SandboxStore | None = None,
    usage: UsageStore | None = None,
    approvals: ApprovalLog | None = None,
    jwt_secret: str | None = None,
    model: str | None = None,
    web_dist: Path = WEB_DIST,
    threads: ThreadStore | None = None,
    fallback_graph: App | None = None,
    trusted_proxy_hops: int = 0,
    api_docs: bool = True,
) -> FastAPI:
    """The web app. Tests pass a graph and its stores and secret; otherwise built from settings."""
    if graph is not None:
        if None in (repo, users, sandboxes, usage, approvals, jwt_secret):
            raise ValueError(
                "Pass repo, users, sandboxes, usage, approvals and jwt_secret with graph."
            )
        api = FastAPI(
            title="Plyvant expense assistant", telemetry=NO_REQUEST_SPANS, **_docs(api_docs)
        )
        api.state.graphs = {tier: graph for tier in TIERS}  # One graph serves both in tests.
        api.state.expenses_for = lambda sid: repo  # One store for every session in tests.
        api.state.approvals_for = lambda sid: approvals
        api.state.users = users
        api.state.sandboxes = sandboxes
        api.state.usage = usage
        api.state.jwt_secret = jwt_secret
        api.state.threads = threads or MemoryThreadStore()
        api.state.models = dict.fromkeys(TIERS, model)
        api.state.trusted_proxy_hops = trusted_proxy_hops
        if fallback_graph is not None:
            api.state.graphs[graph_key("presenter", "fallback")] = fallback_graph
            api.state.models[graph_key("presenter", "fallback")] = model
    else:
        setup_logging()
        settings = get_settings()
        jwt_secret = require_jwt_secret(settings)  # Before anything starts.
        tracing = setup_tracing(settings)
        api = FastAPI(
            title="Plyvant expense assistant",
            lifespan=_lifespan(settings, tracing),
            telemetry=NO_REQUEST_SPANS,
            **_docs(settings.api_docs),
        )
        api.state.jwt_secret = jwt_secret
        api.state.trusted_proxy_hops = settings.trusted_proxy_hops
        api.state.models = {tier: m for tier, (_, m, _) in settings.tier_models.items()}
        if settings.presenter_fallback:
            api.state.models[graph_key("presenter", "fallback")] = settings.presenter_fallback[1]
    api.add_middleware(RequestIdMiddleware)
    api.add_exception_handler(Exception, unexpected_error)
    api.state.login_attempts = LoginAttempts()
    api.state.running = RunningSessions()

    @api.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    api.include_router(auth_router, prefix=API_PREFIX)
    api.include_router(conversations_router, prefix=API_PREFIX)
    api.include_router(approvals_router, prefix=API_PREFIX)
    api.include_router(employees_router, prefix=API_PREFIX)
    api.include_router(sandboxes_router, prefix=API_PREFIX)
    if web_dist.is_dir():
        # After the API routes, so they take precedence.
        api.mount("/", StaticFiles(directory=web_dist, html=True), name="web")
    return api


def _docs(enabled: bool) -> dict[str, Any]:
    """FastAPI's documentation routes, or none of them."""
    if enabled:
        return {}
    return {"docs_url": None, "redoc_url": None, "openapi_url": None}


def _lifespan(
    settings: Settings, tracing: TracerProvider | None
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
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
            api.state.graphs = build_graphs(settings, storage.checkpointer)
            api.state.expenses_for = storage.expenses_for
            api.state.approvals_for = storage.approvals_for
            api.state.users = storage.users
            api.state.sandboxes = storage.sandboxes
            api.state.usage = storage.usage
            api.state.threads = storage.threads
            yield
        finally:
            await storage.close()
            if tracing:
                # Uvicorn ends the process with the signal it got, so exit hooks never run.
                tracing.shutdown()

    return lifespan
