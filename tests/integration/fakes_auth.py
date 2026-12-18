"""An in-memory user store and helpers to build a logged-in test client."""

import uuid
from typing import Any

from fastapi.testclient import TestClient

from expense_compliance.api.main import create_app
from expense_compliance.auth.models import User
from expense_compliance.auth.passwords import hash_password
from expense_compliance.expenses.repository import ExpenseRepository
from expense_compliance.orchestration.supervisor import App as Graph

SECRET = "s" * 32
DEMO_PASSWORD = "demo-password"
PRESENTER_PASSWORD = "presenter-password"
# Hashing is slow on purpose; hash once for every test.
_DEMO_HASH = hash_password(DEMO_PASSWORD)
_PRESENTER_HASH = hash_password(PRESENTER_PASSWORD)


class MemoryUserStore:
    def __init__(self, *users: User) -> None:
        self.users = {u.id: u for u in users}

    async def get(self, user_id: int) -> User | None:
        return self.users.get(user_id)

    async def by_username(self, username: str) -> User | None:
        return next((u for u in self.users.values() if u.username == username), None)


class MemorySandboxStore:
    """Records sandboxes instead of copying expenses."""

    def __init__(self) -> None:
        self.created: list[tuple[int, str]] = []  # (user_id, ip_hash)
        self.refilled: list[str] = []

    async def create(self, user_id: int, ip_hash: str) -> str:
        self.created.append((user_id, ip_hash))
        return str(uuid.uuid4())

    async def refill(self, sid: str) -> None:
        self.refilled.append(sid)


def demo_users() -> MemoryUserStore:
    return MemoryUserStore(User(1, "demo", _DEMO_HASH, "demo", "E1001", 0))


def both_users() -> MemoryUserStore:
    """The demo account and the presenter, who starts as E1002."""
    return MemoryUserStore(
        User(1, "demo", _DEMO_HASH, "demo", "E1001", 0),
        User(2, "presenter", _PRESENTER_HASH, "presenter", "E1002", 0),
    )


def api_client(
    graph: Graph,
    repo: ExpenseRepository,
    users: MemoryUserStore | None = None,
    sandboxes: MemorySandboxStore | None = None,
    **kwargs: Any,
) -> TestClient:
    """A client over https, so the Secure session cookie is sent back. Not logged in."""
    app = create_app(
        graph,
        repo,
        users=users or demo_users(),
        sandboxes=sandboxes or MemorySandboxStore(),
        jwt_secret=SECRET,
        **kwargs,
    )
    return TestClient(app, base_url="https://testserver")


def log_in(api: TestClient, username: str = "demo", password: str = DEMO_PASSWORD) -> TestClient:
    response = api.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return api
