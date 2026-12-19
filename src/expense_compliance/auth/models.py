"""Accounts and the identity a request acts for."""

from dataclasses import dataclass
from typing import Literal

from expense_compliance.core.config import Provider

Tier = Literal["demo", "presenter"]


@dataclass(frozen=True)
class User:
    id: int
    username: str
    password_hash: str
    tier: Tier
    employee_id: str
    token_version: int


@dataclass(frozen=True)
class CurrentUser:
    """Read from a verified token. Never from the request body."""

    user_id: int
    username: str
    tier: Tier
    employee_id: str
    sid: str
    provider: Provider = "primary"  # The model for new conversations.
