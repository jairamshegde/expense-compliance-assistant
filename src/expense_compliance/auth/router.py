"""Login and logout. The session is a signed token in an HttpOnly cookie."""

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from expense_compliance.api.deps import (
    JwtSecretDep,
    LoginAttemptsDep,
    SandboxesDep,
    UsageDep,
    UsersDep,
)
from expense_compliance.auth.client_ip import client_ip
from expense_compliance.auth.dependencies import COOKIE_NAME, LOG_IN, CurrentUserDep
from expense_compliance.auth.models import User
from expense_compliance.auth.passwords import DUMMY_HASH, verify_password
from expense_compliance.auth.schemas import EmployeeRequest, LoginRequest, ProviderRequest
from expense_compliance.auth.tokens import issue_token
from expense_compliance.core.config import (
    PRESENTER_EMPLOYEES,
    TIER_LIMITS,
    TOKEN_LIFETIME,
    graph_key,
)
from expense_compliance.limits.checks import DAILY_MESSAGES
from expense_compliance.sandboxes.store import ip_hash

router = APIRouter(prefix="/auth", tags=["auth"])

WRONG = "Wrong username or password."
TOO_MANY = "Too many failed logins. Try again in 15 minutes."
LOGINS_TODAY = "This network has used today's {} demo logins. Try again tomorrow."
PRESENTER_ONLY = "Only the presenter account can switch employees."
PRESENTER_MODELS = "Only the presenter account can switch models."
NO_FALLBACK = "No fallback model is configured."
CHOOSE = f"Choose one of: {', '.join(PRESENTER_EMPLOYEES)}."


@router.post("/login")
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    users: UsersDep,
    secret: JwtSecretDep,
    attempts: LoginAttemptsDep,
    sandboxes: SandboxesDep,
    usage: UsageDep,
) -> dict[str, Any]:
    _log_proxy_chain(request, secret)  # Temporary: removed once the hop count is confirmed.
    ip = client_ip(request, request.app.state.trusted_proxy_hops)
    now = datetime.now(UTC)
    # Checked first: a blocked address is refused even with the right password.
    if attempts.blocked(ip, now):
        raise HTTPException(429, TOO_MANY)
    user = await users.by_username(body.username)
    # An unknown username still runs one hash check, so it answers as slowly as a wrong password.
    if not verify_password(user.password_hash if user else DUMMY_HASH, body.password) or not user:
        attempts.failed(ip, now)
        raise HTTPException(401, WRONG)
    network = ip_hash(ip, secret)
    limits = TIER_LIMITS[user.tier]
    # Quota checks come after the password, so they say nothing to someone without it.
    if limits.logins_per_ip_per_day is not None:
        day = now.date()
        if await sandboxes.logins_today(user.id, network, day) >= limits.logins_per_ip_per_day:
            raise HTTPException(429, LOGINS_TODAY.format(limits.logins_per_ip_per_day))
        if await usage.tokens_today(user.id, day) >= limits.tokens_per_day:
            raise HTTPException(429, DAILY_MESSAGES[user.tier])
    # Each login gets its own copy of the sample data.
    sid = await sandboxes.create(user.id, network)
    _set_session(response, user, issue_token(user, sid, secret, now))
    return _account(user, user.employee_id)


@router.post("/employee")
async def switch_employee(
    body: EmployeeRequest,
    response: Response,
    current: CurrentUserDep,
    users: UsersDep,
    secret: JwtSecretDep,
) -> dict[str, Any]:
    """The presenter acts as another employee. Same session, so the same sandbox."""
    if current.tier != "presenter":
        raise HTTPException(403, PRESENTER_ONLY)
    if body.employee_id not in PRESENTER_EMPLOYEES:
        raise HTTPException(422, CHOOSE)
    user = await users.get(current.user_id)
    if user is None:
        raise HTTPException(401, LOG_IN)
    now = datetime.now(UTC)
    token = issue_token(user, current.sid, secret, now, body.employee_id, current.provider)
    _set_session(response, user, token)
    return _account(user, body.employee_id)


@router.post("/provider")
async def switch_provider(
    body: ProviderRequest,
    request: Request,
    response: Response,
    current: CurrentUserDep,
    users: UsersDep,
    secret: JwtSecretDep,
) -> dict[str, Any]:
    """The presenter moves new conversations to the fallback model, or back. Each existing
    conversation stays on the model it started with."""
    if current.tier != "presenter":
        raise HTTPException(403, PRESENTER_MODELS)
    # Switching back to primary always works, also after the fallback was removed.
    has_fallback = graph_key("presenter", "fallback") in request.app.state.graphs
    if body.provider == "fallback" and not has_fallback:
        raise HTTPException(422, NO_FALLBACK)
    user = await users.get(current.user_id)
    if user is None:
        raise HTTPException(401, LOG_IN)
    now = datetime.now(UTC)
    token = issue_token(user, current.sid, secret, now, current.employee_id, body.provider)
    _set_session(response, user, token)
    return {**_account(user, current.employee_id), "provider": body.provider}


@router.post("/logout", status_code=204)
async def logout() -> Response:
    """Clears the cookie only: the demo account is shared, so other sessions stay valid."""
    response = Response(status_code=204)
    response.delete_cookie(COOKIE_NAME, path="/", secure=True, httponly=True, samesite="lax")
    return response


def _log_proxy_chain(request: Request, secret: str) -> None:
    """Temporary: the shape of the proxy chain, as keyed hashes, never raw addresses."""

    def h(value: str | None) -> str:
        return ip_hash(value, secret)[:8] if value else "-"

    header = ",".join(request.headers.getlist("x-forwarded-for"))
    entries = [h(e.strip()) for e in header.split(",") if e.strip()]
    logging.getLogger("uvicorn.error").info(
        "proxy chain: peer=%s xff=%s cf=%s true=%s real=%s",
        h(request.client.host if request.client else None),
        entries,
        h(request.headers.get("cf-connecting-ip")),
        h(request.headers.get("true-client-ip")),
        h(request.headers.get("x-real-ip")),
    )


def _set_session(response: Response, user: User, token: str) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=int(TOKEN_LIFETIME[user.tier].total_seconds()),
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )


def _account(user: User, employee_id: str) -> dict[str, Any]:
    return {"username": user.username, "tier": user.tier, "employee_id": employee_id}
