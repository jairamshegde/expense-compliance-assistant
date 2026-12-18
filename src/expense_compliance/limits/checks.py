"""The tier checks a route runs before it starts a model run."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Literal

from expense_compliance.auth.models import CurrentUser
from expense_compliance.core.config import TIER_LIMITS
from expense_compliance.limits.store import UsageStore

DAILY_MESSAGES = {
    "demo": "The demo has reached today's usage limit. Try again tomorrow.",
    "presenter": "Today's usage limit is reached. Try again tomorrow.",
}


@dataclass(frozen=True)
class LimitHit:
    which: Literal["turns", "daily_tokens"]
    message: str


def today() -> date:
    """Usage days are UTC dates."""
    return datetime.now(UTC).date()


async def turns_left(user: CurrentUser, usage: UsageStore) -> int | None:
    """Chat messages left in this session; None when the tier has no limit."""
    limit = TIER_LIMITS[user.tier].turns_per_session
    if limit is None:
        return None
    return max(0, limit - await usage.turns(user.sid))


async def ceiling_limit(user: CurrentUser, usage: UsageStore, day: date) -> LimitHit | None:
    """The account's daily token ceiling, shared by all its sessions."""
    if await usage.tokens_today(user.user_id, day) >= TIER_LIMITS[user.tier].tokens_per_day:
        return LimitHit("daily_tokens", DAILY_MESSAGES[user.tier])
    return None


async def turn_limit(user: CurrentUser, usage: UsageStore, day: date) -> LimitHit | None:
    """Before a chat message: the session's turns first, then the daily ceiling."""
    if await turns_left(user, usage) == 0:
        limit = TIER_LIMITS[user.tier].turns_per_session
        return LimitHit(
            "turns",
            f"You've used all {limit} messages in this demo session. "
            "Log in again to start a new one.",
        )
    return await ceiling_limit(user, usage, day)
