"""Failed logins per IP address, in memory. A restart clears them (one process on the host)."""

from collections import defaultdict, deque
from datetime import datetime, timedelta


class LoginAttempts:
    """Blocks an IP address after `max_failures` failed logins within `window`."""

    def __init__(self, max_failures: int = 10, window: timedelta = timedelta(minutes=15)) -> None:
        self._max = max_failures
        self._window = window
        self._failures: defaultdict[str, deque[datetime]] = defaultdict(deque)

    def blocked(self, ip: str, now: datetime) -> bool:
        return len(self._recent(ip, now)) >= self._max

    def failed(self, ip: str, now: datetime) -> None:
        self._recent(ip, now).append(now)

    def _recent(self, ip: str, now: datetime) -> deque[datetime]:
        failures = self._failures[ip]
        while failures and failures[0] <= now - self._window:
            failures.popleft()
        return failures
