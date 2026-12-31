"""The worker's sign of life: a Redis key that expires when the worker stops writing it."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import structlog

_log = structlog.get_logger("worker")

BEAT_KEY = "cvo:worker:beat"
BEAT_EVERY_S = 15
BEAT_TTL_S = 60


async def beat_forever(
    redis: Any, *, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
) -> None:
    while True:
        try:
            await redis.set(BEAT_KEY, "1", ex=BEAT_TTL_S)
        except Exception as exc:  # one failed write must not end the beat
            _log.warning("worker.beat_failed", error_type=type(exc).__name__)
        await sleep(BEAT_EVERY_S)
