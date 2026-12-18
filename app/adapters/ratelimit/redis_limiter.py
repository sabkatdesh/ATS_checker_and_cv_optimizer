from contextlib import suppress

from pydantic import SecretStr

from app.adapters.redis_common import REDIS_DOWN, build_client
from app.ports.rate_limit import LimiterUnavailable, RateDecision


def retry_after_s(ttl: int, window_s: int) -> int:
    """TTL rounds to the nearest second, so 0 means under half a second is left: wait 1s.

    -1 (no expiry) and -2 (no key) are not expected after the pipeline; fall back to the window.
    """
    if ttl >= 1:
        return ttl
    return 1 if ttl == 0 else window_s


class RedisLimiter:
    """Fixed window: INCR, EXPIRE NX (window opens at the first hit) and TTL in one pipeline."""

    def __init__(self, url: SecretStr, *, socket_timeout_s: float = 2.0) -> None:
        self._redis = build_client(url, socket_timeout_s)

    async def aclose(self) -> None:
        with suppress(*REDIS_DOWN):
            await self._redis.aclose()

    async def hit(self, bucket: str, limit: int, window_s: int) -> RateDecision:
        key = f"rl:{bucket}"
        try:
            async with self._redis.pipeline(transaction=True) as pipe:
                pipe.incr(key)
                pipe.expire(key, window_s, nx=True)
                pipe.ttl(key)
                count, _, ttl = await pipe.execute()
        except REDIS_DOWN as exc:
            raise LimiterUnavailable(type(exc).__name__) from None
        if count <= limit:
            return RateDecision(allowed=True, retry_after_s=0)
        return RateDecision(allowed=False, retry_after_s=retry_after_s(ttl, window_s))
