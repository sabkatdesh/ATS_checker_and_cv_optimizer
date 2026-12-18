import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.ports.clock import Clock
from app.ports.queue import Handlers, QueueUnavailable, TaskName, arq_job_id


@dataclass
class _Entry:
    task: TaskName
    job_id: str
    run_at: datetime
    enqueue_seq: int = 0
    state: str = "queued"  # queued | running | done


class MemoryQueue:
    """In-process JobQueue for tests. Time comes from the injected Clock, never the wall clock."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._entries: dict[str, _Entry] = {}
        self._running: dict[str, asyncio.Task[object]] = {}
        self.down = False  # test hook: simulate an unreachable backend
        self.ctx: dict[str, Any] = {}  # what each handler gets as ctx, like Arq's worker ctx

    def _check(self) -> None:
        if self.down:
            raise QueueUnavailable("memory queue marked down")

    async def enqueue(
        self, task: TaskName, job_id: str, *, enqueue_seq: int, defer_s: float = 0
    ) -> str:
        self._check()
        arq_id = arq_job_id(task, job_id, enqueue_seq)
        if arq_id not in self._entries:
            run_at = self._clock.now() + timedelta(seconds=defer_s)
            self._entries[arq_id] = _Entry(task, job_id, run_at, enqueue_seq)
        return arq_id

    async def abort(self, arq_id: str, *, timeout_s: float = 2.0) -> bool:
        self._check()
        entry = self._entries.get(arq_id)
        if entry is None or entry.state == "done":
            return False
        if entry.state == "queued":
            entry.state = "done"
            return True
        running = self._running.get(arq_id)
        if running is None:
            return False
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)
        return True

    async def exists(self, arq_id: str) -> bool:
        self._check()
        entry = self._entries.get(arq_id)
        return entry is not None and entry.state != "done"

    async def ping(self) -> None:
        self._check()

    def _ctx(self, arq_id: str) -> dict[str, Any]:
        return {**self.ctx, "job_id": arq_id}

    async def run_until_idle(self, handlers: Handlers) -> None:
        """Run every task that is due, oldest first, until none is due.

        Deferred tasks stay queued until the caller advances the clock and calls this again.
        A handler's exception propagates so a broken test handler is not silently swallowed.
        """
        while True:
            due = [
                (arq_id, e)
                for arq_id, e in self._entries.items()
                if e.state == "queued" and e.run_at <= self._clock.now()
            ]
            if not due:
                return
            arq_id, entry = min(due, key=lambda item: item[1].run_at)
            entry.state = "running"
            task = asyncio.ensure_future(
                handlers[entry.task](self._ctx(arq_id), entry.job_id, entry.enqueue_seq)
            )
            self._running[arq_id] = task
            try:
                await task
            except asyncio.CancelledError:
                if not task.cancelled():
                    raise  # the caller was cancelled, not the handler
            finally:
                self._running.pop(arq_id, None)
                entry.state = "done"
