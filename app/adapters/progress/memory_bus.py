import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

import structlog

from app.ports.clock import Clock
from app.ports.progress import BusUnavailable, WireEvent


class MemoryBus:
    """In-process ProgressBus for tests; cancel-flag expiry follows the injected Clock."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._subs: dict[str, list[asyncio.Queue[WireEvent]]] = {}
        self._cancel_until: dict[str, datetime] = {}
        self.down = False  # test hook: simulate an unreachable backend

    def _check(self) -> None:
        if self.down:
            raise BusUnavailable("memory bus marked down")

    async def publish(self, job_id: str, event: WireEvent) -> None:
        try:
            self._check()
        except BusUnavailable:
            structlog.get_logger("progress").warning("progress_publish_failed", job_id=job_id)
            return
        for q in self._subs.get(job_id, []):
            q.put_nowait(event)

    @asynccontextmanager
    async def subscribe(self, job_id: str) -> AsyncIterator[AsyncIterator[WireEvent]]:
        self._check()
        q: asyncio.Queue[WireEvent] = asyncio.Queue()
        self._subs.setdefault(job_id, []).append(q)

        async def events() -> AsyncGenerator[WireEvent]:
            while True:
                yield await q.get()

        it = events()
        try:
            yield it
        finally:
            await it.aclose()
            self._subs[job_id].remove(q)

    async def set_cancel(self, job_id: str, ttl_s: int) -> None:
        self._check()
        self._cancel_until[job_id] = self._clock.now() + timedelta(seconds=ttl_s)

    async def is_cancelled(self, job_id: str) -> bool:
        self._check()
        until = self._cancel_until.get(job_id)
        return until is not None and self._clock.now() < until

    async def ping(self) -> None:
        self._check()
