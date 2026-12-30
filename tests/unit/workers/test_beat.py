import asyncio

from app.workers.beat import BEAT_KEY, BEAT_TTL_S, beat_forever


class FakeRedis:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    async def set(self, key: str, _value: str, ex: int) -> None:
        self.calls.append((key, ex))
        if len(self.calls) == 1:
            raise ConnectionError("one blip")


def test_the_beat_is_written_again_after_a_failure() -> None:
    redis, waits = FakeRedis(), []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 3:
            raise asyncio.CancelledError

    async def run() -> None:
        try:
            await beat_forever(redis, sleep=sleep)
        except asyncio.CancelledError:
            pass

    asyncio.run(run())
    assert redis.calls == [(BEAT_KEY, BEAT_TTL_S)] * 3
    assert waits == [15, 15, 15]
