import asyncio
import uuid

import pytest
import redis.asyncio as aioredis

from app.adapters.progress.memory_bus import MemoryBus
from app.adapters.progress.redis_bus import RedisBus
from app.ports.progress import BusUnavailable, ProgressBus, WireEvent
from tests.contract.ports_env import DEAD_URL, KINDS, Closers, Env, needs_redis, scratch_url
from tests.fakes.frozen_clock import FrozenClock


@pytest.fixture(params=KINDS)
def env(request: pytest.FixtureRequest, closers: Closers) -> Env[ProgressBus]:
    if request.param == "memory":
        clock = FrozenClock()

        def down() -> ProgressBus:
            b = MemoryBus(clock)
            b.down = True
            return b

        async def advance(seconds: float) -> None:
            clock.advance(seconds)

        return Env("memory", lambda: MemoryBus(clock), down, advance)

    url = scratch_url()

    def make(dead: bool = False) -> ProgressBus:
        b = RedisBus(DEAD_URL if dead else url)
        closers.append(b.aclose)
        return b

    async def advance(seconds: float) -> None:
        await asyncio.sleep(seconds)

    return Env("redis", make, lambda: make(dead=True), advance)


def _ev(seq: int, type_: str = "stage") -> WireEvent:
    return WireEvent(seq=seq, type=type_, data={"pct": seq * 10})


async def _take(it, n: int) -> list[WireEvent]:  # type: ignore[no-untyped-def]
    async def go() -> list[WireEvent]:
        return [await it.__anext__() for _ in range(n)]

    return await asyncio.wait_for(go(), timeout=5)


async def test_publish_then_subscribe_receives_in_order(env: Env[ProgressBus]) -> None:
    bus = env.make()
    async with bus.subscribe("job-1") as events:
        for seq in (1, 2, 3):
            await bus.publish("job-1", _ev(seq))
        got = await _take(events, 3)
    assert got == [_ev(1), _ev(2), _ev(3)]


async def test_subscribe_isolated_per_job(env: Env[ProgressBus]) -> None:
    bus = env.make()
    async with bus.subscribe("job-a") as a, bus.subscribe("job-b") as b:
        await bus.publish("job-b", _ev(1, "b-only"))
        await bus.publish("job-a", _ev(2, "a-only"))
        assert await _take(a, 1) == [_ev(2, "a-only")]
        assert await _take(b, 1) == [_ev(1, "b-only")]


async def test_publish_never_raises_when_down(env: Env[ProgressBus]) -> None:
    await env.make_down().publish("job-1", _ev(1))


async def test_down_bus_raises_bus_unavailable(env: Env[ProgressBus]) -> None:
    down = env.make_down()
    with pytest.raises(BusUnavailable):
        await down.ping()
    with pytest.raises(BusUnavailable):
        await down.set_cancel("job-1", 10)
    with pytest.raises(BusUnavailable):
        await down.is_cancelled("job-1")
    with pytest.raises(BusUnavailable):
        async with down.subscribe("job-1"):
            pass


async def test_cancel_flag_ttl(env: Env[ProgressBus]) -> None:
    bus = env.make()
    assert await bus.is_cancelled("job-1") is False
    await bus.set_cancel("job-1", 1)
    assert await bus.is_cancelled("job-1") is True
    assert await bus.is_cancelled("job-2") is False
    await env.advance(1.3)
    assert await bus.is_cancelled("job-1") is False


async def test_ping_ok(env: Env[ProgressBus]) -> None:
    await env.make().ping()


@needs_redis
async def test_redis_uses_documented_channel_and_key(closers: Closers) -> None:
    url = scratch_url()
    bus = RedisBus(url)
    closers.append(bus.aclose)
    raw = aioredis.from_url(url.get_secret_value())
    closers.append(raw.aclose)
    job = uuid.uuid4().hex
    await bus.set_cancel(job, 30)
    assert await raw.exists(f"cancel:{job}") == 1
    assert 0 < await raw.ttl(f"cancel:{job}") <= 30
    pubsub = raw.pubsub()
    await pubsub.subscribe(f"job:{job}")
    await bus.publish(job, _ev(7))
    msg = None
    for _ in range(20):
        msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.5)
        if msg:
            break
    await pubsub.aclose()
    assert msg is not None and b'"seq": 7' in msg["data"]
