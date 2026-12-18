"""Login and logout. The session is a signed token in an HttpOnly cookie."""

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from expense_compliance.api.deps import JwtSecretDep, LoginAttemptsDep, SandboxesDep, UsersDep
from expense_compliance.auth.dependencies import COOKIE_NAME
from expense_compliance.auth.passwords import DUMMY_HASH, verify_password
from expense_compliance.auth.schemas import LoginRequest
from expense_compliance.auth.tokens import issue_token
from expense_compliance.core.config import TOKEN_LIFETIME
from expense_compliance.sandboxes.store import ip_hash

router = APIRouter(prefix="/auth", tags=["auth"])

WRONG = "Wrong username or password."
TOO_MANY = "Too many failed logins. Try again in 15 minutes."


@router.post("/login")
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    users: UsersDep,
    secret: JwtSecretDep,
    attempts: LoginAttemptsDep,
    sandboxes: SandboxesDep,
) -> dict[str, Any]:
    ip = request.client.host if request.client else "unknown"
    now = datetime.now(UTC)
    # Checked first: a blocked address is refused even with the right password.
    if attempts.blocked(ip, now):
        raise HTTPException(429, TOO_MANY)
    user = await users.by_username(body.username)
    # An unknown username still runs one hash check, so it answers as slowly as a wrong password.
    if not verify_password(user.password_hash if user else DUMMY_HASH, body.password) or not user:
        attempts.failed(ip, now)
        raise HTTPException(401, WRONG)
    # Each login gets its own copy of the sample data.
    sid = await sandboxes.create(user.id, ip_hash(ip, secret))
    token = issue_token(user, sid, secret, now)
    lifetime = int(TOKEN_LIFETIME[user.tier].total_seconds())
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=lifetime,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )
    return {"username": user.username, "tier": user.tier, "employee_id": user.employee_id}


@router.post("/logout", status_code=204)
async def logout() -> Response:
    """Clears the cookie only: the demo account is shared, so other sessions stay valid."""
    response = Response(status_code=204)
    response.delete_cookie(COOKIE_NAME, path="/", secure=True, httponly=True, samesite="lax")
    return response
