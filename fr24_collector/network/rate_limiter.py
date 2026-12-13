"""Thread-safe shared minimum-interval request limiter."""
from __future__ import annotations

import threading
import time
from typing import Callable


class RateLimiter:
    def __init__(
        self,
        min_interval_seconds: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        if min_interval_seconds < 0:
            raise ValueError("min_interval_seconds must be non-negative")
        self.min_interval_seconds = float(min_interval_seconds)
        self._clock = clock
        self._sleep = sleeper
        self._lock = threading.Lock()
        self._last_request_at: float | None = None

    def acquire(self) -> float:
        """Wait for the shared budget; return actual wait duration."""
        with self._lock:
            now = self._clock()
            wait = 0.0
            if self._last_request_at is not None:
                wait = max(0.0, self.min_interval_seconds - (now - self._last_request_at))
            if wait:
                self._sleep(wait)
            self._last_request_at = self._clock()
            return wait
