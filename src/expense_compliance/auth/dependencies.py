"""The current user, from the signed session cookie."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request

from expense_compliance.auth.models import CurrentUser
from expense_compliance.auth.store import UserStore
from expense_compliance.auth.tokens import InvalidToken, read_token

COOKIE_NAME = "session"
LOG_IN = "Log in to continue."


async def current_user(request: Request) -> CurrentUser:
    """Who the request acts for. Any missing, invalid, expired or outdated token is a 401."""
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(401, LOG_IN)
    try:
        claims = read_token(token, request.app.state.jwt_secret)
        user_id = int(claims["sub"])
    except (InvalidToken, ValueError) as e:
        raise HTTPException(401, LOG_IN) from e
    users: UserStore = request.app.state.users
    user = await users.get(user_id)
    # A changed password raises token_version, which ends the sessions issued before it.
    if user is None or user.token_version != claims["ver"]:
        raise HTTPException(401, LOG_IN)
    return CurrentUser(
        user_id=user.id,
        username=user.username,
        tier=claims["tier"],
        employee_id=claims["employee_id"],
        sid=claims["sid"],
        provider="fallback" if claims.get("provider") == "fallback" else "primary",
    )


CurrentUserDep = Annotated[CurrentUser, Depends(current_user)]
