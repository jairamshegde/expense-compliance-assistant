"""The failed-login limit per IP address."""

from datetime import UTC, datetime, timedelta

from expense_compliance.auth.limits import LoginAttempts

NOW = datetime(2026, 12, 17, 12, tzinfo=UTC)


def fail(attempts: LoginAttempts, ip: str, times: int) -> None:
    for _ in range(times):
        attempts.failed(ip, NOW)


def test_blocked_after_ten_failures() -> None:
    attempts = LoginAttempts()
    fail(attempts, "1.1.1.1", 9)
    assert not attempts.blocked("1.1.1.1", NOW)

    fail(attempts, "1.1.1.1", 1)
    assert attempts.blocked("1.1.1.1", NOW)


def test_free_again_after_fifteen_minutes() -> None:
    attempts = LoginAttempts()
    fail(attempts, "1.1.1.1", 10)

    assert attempts.blocked("1.1.1.1", NOW + timedelta(minutes=14))
    assert not attempts.blocked("1.1.1.1", NOW + timedelta(minutes=15))


def test_ip_addresses_are_independent() -> None:
    attempts = LoginAttempts()
    fail(attempts, "1.1.1.1", 10)

    assert not attempts.blocked("2.2.2.2", NOW)
