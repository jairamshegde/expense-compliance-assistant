"""Signed session tokens (JWT, HS256)."""

from datetime import datetime
from typing import Any

import jwt

from expense_compliance.auth.models import User
from expense_compliance.core.config import TOKEN_LIFETIME, Provider

_ALGORITHM = "HS256"
# `provider` is optional: a token without it uses the primary model.
_CLAIMS = ["sub", "tier", "employee_id", "sid", "ver", "iat", "exp"]


class InvalidToken(Exception):
    """The token is malformed, tampered with, expired or missing a claim."""


def issue_token(
    user: User,
    sid: str,
    secret: str,
    now: datetime,
    employee_id: str | None = None,
    provider: Provider = "primary",
) -> str:
    """A token for the user's session. `employee_id` replaces the account's own employee;
    `provider` picks the model for new conversations."""
    claims = {
        "sub": str(user.id),
        "tier": user.tier,
        "employee_id": employee_id or user.employee_id,
        "sid": sid,
        "provider": provider,
        "ver": user.token_version,
        "iat": now,
        "exp": now + TOKEN_LIFETIME[user.tier],
    }
    return jwt.encode(claims, secret, algorithm=_ALGORITHM)


def read_token(token: str, secret: str) -> dict[str, Any]:
    """The claims of a token signed with `secret` that has not expired."""
    try:
        claims: dict[str, Any] = jwt.decode(
            token, secret, algorithms=[_ALGORITHM], options={"require": _CLAIMS}
        )
    except jwt.PyJWTError as e:
        raise InvalidToken(str(e)) from e
    return claims
