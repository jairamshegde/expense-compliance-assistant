"""The keyed hash that stands in for a client IP address."""

from expense_compliance.sandboxes.store import ip_hash


def test_ip_hash_is_keyed_and_stable() -> None:
    first = ip_hash("203.0.113.7", "k" * 32)

    assert first == ip_hash("203.0.113.7", "k" * 32)
    assert len(first) == 64 and int(first, 16) >= 0
    assert first != ip_hash("203.0.113.7", "j" * 32)
    assert first != ip_hash("203.0.113.8", "k" * 32)
    assert "203.0.113.7" not in first
