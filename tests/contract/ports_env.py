"""Shared setup for the queue / bus / limiter contract tests.

Memory adapters always run. Redis adapters run only when M6_REDIS_URL is set, and only
against scratch db 15, which is flushed before each test.
"""

import asyncio
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import urlparse

import pytest
import redis
from pydantic import SecretStr

REDIS_URL = os.environ.get("M6_REDIS_URL", "").strip()
SCRATCH_DB = 15
DEAD_URL = SecretStr(f"redis://127.0.0.1:1/{SCRATCH_DB}")  # nothing listens on port 1

needs_redis = pytest.mark.skipif(not REDIS_URL, reason="M6_REDIS_URL not set (Redis contract)")
KINDS = [
    pytest.param("memory", id="memory"),
    pytest.param("redis", id="redis", marks=needs_redis),
]

Closers = list[Callable[[], Awaitable[None]]]


def scratch_url() -> SecretStr:
    """The Redis URL, after refusing anything but db 15, with that db flushed."""
    db = urlparse(REDIS_URL).path.lstrip("/")
    if db != str(SCRATCH_DB):
        pytest.fail(f"M6_REDIS_URL must use scratch db {SCRATCH_DB}, got db {db or '0'}")
    client = redis.Redis.from_url(REDIS_URL)
    try:
        client.flushdb()
    finally:
        client.close()
    return SecretStr(REDIS_URL)


@dataclass
class Env[T]:
    kind: str
    make: Callable[[], T]  # a healthy adapter (tracked for cleanup)
    make_down: Callable[[], T]  # an adapter whose backend is unreachable
    advance: Callable[[float], Awaitable[None]]  # move time forward (fake clock or real sleep)


async def real_sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)
