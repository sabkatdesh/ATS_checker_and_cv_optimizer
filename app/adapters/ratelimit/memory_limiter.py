import math
from datetime import datetime, timedelta

from app.ports.clock import Clock
from app.ports.rate_limit import LimiterUnavailable, RateDecision


class MemoryLimiter:
    """Fixed-window limiter for tests; the window opens at the first hit, like Redis EXPIRE NX."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._windows: dict[str, tuple[datetime, int]] = {}
        self.down = False  # test hook: simulate an unreachable backend

    async def hit(self, bucket: str, limit: int, window_s: int) -> RateDecision:
        if self.down:
            raise LimiterUnavailable("memory limiter marked down")
        now = self._clock.now()
        start, count = self._windows.get(bucket, (now, 0))
        if now >= start + timedelta(seconds=window_s):
            start, count = now, 0
        count += 1
        self._windows[bucket] = (start, count)
        if count <= limit:
            return RateDecision(allowed=True, retry_after_s=0)
        left = (start + timedelta(seconds=window_s) - now).total_seconds()
        return RateDecision(allowed=False, retry_after_s=max(1, math.ceil(left)))
