"""An in-memory user store and helpers to build a logged-in test client."""

import uuid
from collections import defaultdict
from datetime import date
from typing import Any

from fastapi.testclient import TestClient

from expense_compliance.api.main import create_app
from expense_compliance.auth.models import User
from expense_compliance.auth.passwords import hash_password
from expense_compliance.expenses.repository import ExpenseRepository
from expense_compliance.orchestration.supervisor import App as Graph
from tests.integration.fakes import MemoryApprovalLog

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
        self.created: list[tuple[int, str]] = []  # (user_id, ip_hash), all made today
        self.refilled: list[str] = []
        self._latest: dict[int, str] = {}

    async def create(self, user_id: int, ip_hash: str) -> str:
        self.created.append((user_id, ip_hash))
        self._latest[user_id] = str(uuid.uuid4())
        return self._latest[user_id]

    async def latest(self, user_id: int) -> str | None:
        return self._latest.get(user_id)

    async def refill(self, sid: str) -> None:
        self.refilled.append(sid)

    async def logins_today(self, user_id: int, ip_hash: str, day: date) -> int:
        return self.created.count((user_id, ip_hash))


class MemoryUsageStore:
    """Usage by (sid, user_id, day): [requests, input_tokens, output_tokens]."""

    def __init__(self) -> None:
        self.rows: dict[tuple[str, int, date], list[int]] = defaultdict(lambda: [0, 0, 0])

    async def turns(self, sid: str) -> int:
        return sum(r[0] for (s, _, _), r in self.rows.items() if s == sid)

    async def tokens_today(self, user_id: int, day: date) -> int:
        return sum(r[1] + r[2] for (_, u, d), r in self.rows.items() if (u, d) == (user_id, day))

    async def record(
        self,
        sid: str,
        user_id: int,
        day: date,
        requests: int,
        input_tokens: int,
        output_tokens: int,
    ) -> None:
        row = self.rows[(sid, user_id, day)]
        row[0] += requests
        row[1] += input_tokens
        row[2] += output_tokens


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
    usage: MemoryUsageStore | None = None,
    approvals: MemoryApprovalLog | None = None,
    **kwargs: Any,
) -> TestClient:
    """A client over https, so the Secure session cookie is sent back. Not logged in."""
    app = create_app(
        graph,
        repo,
        users=users or demo_users(),
        sandboxes=sandboxes or MemorySandboxStore(),
        usage=usage or MemoryUsageStore(),
        approvals=approvals or MemoryApprovalLog(),
        jwt_secret=SECRET,
        **kwargs,
    )
    return TestClient(app, base_url="https://testserver")


def log_in(api: TestClient, username: str = "demo", password: str = DEMO_PASSWORD) -> TestClient:
    response = api.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return api
