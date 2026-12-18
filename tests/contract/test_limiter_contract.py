import asyncio
import uuid

import pytest

from app.adapters.ratelimit.memory_limiter import MemoryLimiter
from app.adapters.ratelimit.redis_limiter import RedisLimiter
from app.ports.rate_limit import LimiterUnavailable, RateLimiter
from tests.contract.ports_env import DEAD_URL, KINDS, Closers, Env, scratch_url
from tests.fakes.frozen_clock import FrozenClock


@pytest.fixture(params=KINDS)
def env(request: pytest.FixtureRequest, closers: Closers) -> Env[RateLimiter]:
    if request.param == "memory":
        clock = FrozenClock()

        def down() -> RateLimiter:
            lim = MemoryLimiter(clock)
            lim.down = True
            return lim

        async def advance(seconds: float) -> None:
            clock.advance(seconds)

        return Env("memory", lambda: MemoryLimiter(clock), down, advance)

    url = scratch_url()

    def make(dead: bool = False) -> RateLimiter:
        lim = RedisLimiter(DEAD_URL if dead else url)
        closers.append(lim.aclose)
        return lim

    async def advance(seconds: float) -> None:
        await asyncio.sleep(seconds)

    return Env("redis", make, lambda: make(dead=True), advance)


async def test_limiter_allows_limit_then_blocks_with_retry_after(env: Env[RateLimiter]) -> None:
    lim = env.make()
    bucket = f"user:{uuid.uuid4().hex}"
    for _ in range(3):
        decision = await lim.hit(bucket, 3, 60)
        assert decision.allowed and decision.retry_after_s == 0
    blocked = await lim.hit(bucket, 3, 60)
    assert not blocked.allowed
    assert 1 <= blocked.retry_after_s <= 60
    assert (await lim.hit(f"user:{uuid.uuid4().hex}", 3, 60)).allowed  # other buckets unaffected


async def test_limiter_window_resets(env: Env[RateLimiter]) -> None:
    lim = env.make()
    assert (await lim.hit("b", 1, 1)).allowed
    assert not (await lim.hit("b", 1, 1)).allowed
    await env.advance(1.3)
    assert (await lim.hit("b", 1, 1)).allowed


async def test_limiter_down_raises_limiter_unavailable(env: Env[RateLimiter]) -> None:
    with pytest.raises(LimiterUnavailable):
        await env.make_down().hit("b", 1, 60)


@pytest.mark.parametrize(("ttl", "expected"), [(5, 5), (1, 1), (0, 1), (-1, 60), (-2, 60)])
def test_retry_after_never_jumps_to_window_at_window_end(ttl: int, expected: int) -> None:
    from app.adapters.ratelimit.redis_limiter import retry_after_s

    assert retry_after_s(ttl, 60) == expected
