"""Requests per minute per API key, counted in memory.

One process, one counter: with several workers or replicas each keeps its own count, so the
effective limit multiplies. A shared store (for example Redis) would be needed there.
"""

import math
import time
from collections import deque
from collections.abc import Callable

WINDOW_S = 60.0


class RateLimiter:
    """A sliding window: at most `per_minute` accepted requests in any 60 seconds."""

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.per_minute = per_minute
        self._clock = clock
        self._accepted: dict[str, deque[float]] = {}

    def acquire(self, key: str) -> int | None:
        """Count one request. None if it may proceed, else the whole seconds to wait.

        A refused request is not counted, so a client that keeps retrying is not locked out.
        """
        if self.per_minute <= 0:
            return None
        now = self._clock()
        window = self._accepted.setdefault(key, deque())
        while window and now - window[0] >= WINDOW_S:
            window.popleft()
        if len(window) >= self.per_minute:
            return max(1, math.ceil(WINDOW_S - (now - window[0])))
        window.append(now)
        return None
