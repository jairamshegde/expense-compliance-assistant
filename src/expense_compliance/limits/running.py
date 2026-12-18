"""One run at a time per session, so parallel requests can't pass the turn and daily limits together.

Turns and tokens are recorded when a run ends. Without this, many requests sent at once would
all pass the checks before any of them is recorded. The app runs as one process, so memory is
enough.
"""

import time
from collections.abc import Callable

# A run whose stream never started never calls finish; its session is free again after this.
RUN_TIMEOUT_SECONDS = 600


class RunningSessions:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._started: dict[str, float] = {}

    def start(self, sid: str) -> bool:
        """Marks the session as running. False when it already has a run in progress."""
        now = self._clock()
        started = self._started.get(sid)
        if started is not None and now - started < RUN_TIMEOUT_SECONDS:
            return False
        self._started[sid] = now
        return True

    def finish(self, sid: str) -> None:
        self._started.pop(sid, None)
