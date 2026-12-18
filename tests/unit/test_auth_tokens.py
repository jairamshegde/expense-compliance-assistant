"""Password hashing and session tokens."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from expense_compliance.auth.models import User
from expense_compliance.auth.passwords import hash_password, verify_password
from expense_compliance.auth.tokens import InvalidToken, issue_token, read_token

SECRET = "s" * 32
USER = User(7, "demo", hash_password("pw-123456"), "demo", "E1001", 3)
NOW = datetime(2026, 12, 17, 12, tzinfo=UTC)


def test_password_round_trip() -> None:
    assert verify_password(USER.password_hash, "pw-123456")
    assert not verify_password(USER.password_hash, "wrong")
    assert not verify_password("not-a-hash", "pw-123456")


def test_long_password_round_trip() -> None:
    # Over bcrypt's 72-byte limit, in multi-byte UTF-8: argon2 must hash and check all of it.
    long = "pässwörd-" * 30
    assert len(long.encode()) > 72
    hashed = hash_password(long)

    assert verify_password(hashed, long)
    assert not verify_password(hashed, long[:-1])


def test_token_carries_the_claims() -> None:
    claims = read_token(issue_token(USER, "sid-1", SECRET, datetime.now(UTC)), SECRET)

    assert {k: claims[k] for k in ("sub", "tier", "employee_id", "sid", "ver")} == {
        "sub": "7",
        "tier": "demo",
        "employee_id": "E1001",
        "sid": "sid-1",
        "ver": 3,
    }
    assert claims["exp"] - claims["iat"] == 3600


def test_presenter_token_lasts_eight_hours() -> None:
    presenter = User(8, "presenter", USER.password_hash, "presenter", "E1001", 0)

    claims = read_token(issue_token(presenter, "sid-1", SECRET, datetime.now(UTC)), SECRET)

    assert claims["exp"] - claims["iat"] == 8 * 3600


def test_read_token_rejects_expired() -> None:
    token = issue_token(USER, "sid-1", SECRET, NOW - timedelta(hours=2))

    with pytest.raises(InvalidToken):
        read_token(token, SECRET)


def test_read_token_rejects_wrong_secret() -> None:
    token = issue_token(USER, "sid-1", SECRET, datetime.now(UTC))

    with pytest.raises(InvalidToken):
        read_token(token, "t" * 32)


def test_read_token_rejects_alg_none() -> None:
    claims = read_token(issue_token(USER, "sid-1", SECRET, datetime.now(UTC)), SECRET)
    token = jwt.encode(claims, None, algorithm="none")

    with pytest.raises(InvalidToken):
        read_token(token, SECRET)


def test_read_token_rejects_garbage() -> None:
    with pytest.raises(InvalidToken):
        read_token("not.a.token", SECRET)


def test_read_token_rejects_missing_claim() -> None:
    claims = read_token(issue_token(USER, "sid-1", SECRET, datetime.now(UTC)), SECRET)
    del claims["sid"]
    token = jwt.encode(claims, SECRET, algorithm="HS256")

    with pytest.raises(InvalidToken):
        read_token(token, SECRET)


def test_token_can_name_another_employee() -> None:
    token = issue_token(USER, "sid-1", SECRET, datetime.now(UTC), employee_id="E1003")

    assert read_token(token, SECRET)["employee_id"] == "E1003"
