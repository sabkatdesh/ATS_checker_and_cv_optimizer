"""How many heavy runs (generate, resume, resume_cover_letter, import_profile) go at once.

Arq gets one slot more than `max_runs`, so the reaper cron and enforce_cancel always find one.
That only holds if a run waiting for its turn does not sit in a slot: with every run slot taken
the delivery is put back (Arq's Retry, not claimed, no attempt used) and comes again after
BUSY_DEFER_S. Heavy runs never exceed `max_runs`, which also keeps concurrent renders within
the render pool's workers.

The gate also knows which runs this worker has not finished, for graceful_shutdown: the ones
still going, and the ones cut off (Arq cancels its tasks on a signal before on_shutdown).
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import structlog
from arq.worker import Retry

_log = structlog.get_logger("worker")
BUSY_DEFER_S = 2
# Each put-back counts as an Arq try. The jobs table owns the attempts, so Arq must not give
# up first; the reaper times a queued job out long before this many.
MAX_TRIES = 10_000

RunKey = tuple[str, int]  # (job id, enqueue_seq): one delivery


class RunGate:
    def __init__(self, max_runs: int) -> None:
        self._slots = asyncio.Semaphore(max_runs)
        self._running: dict[RunKey, asyncio.Task[Any] | None] = {}
        self._interrupted: set[RunKey] = set()
        self.draining = False

    async def run(self, job_id: str, enqueue_seq: int, work: Callable[[], Awaitable[None]]) -> None:
        if self.draining:  # not claimed: the job stays queued and the reaper delivers it again
            _log.info("worker.draining_skip", job_id=job_id)
            return
        if self._slots.locked():
            raise Retry(defer=BUSY_DEFER_S)
        key = (job_id, enqueue_seq)
        async with self._slots:  # free, so this never waits
            self._running[key] = asyncio.current_task()
            try:
                await work()
            except asyncio.CancelledError:
                self._interrupted.add(key)
                raise
            finally:
                del self._running[key]

    def drain(self) -> None:
        """Start no more runs."""
        self.draining = True

    def tasks(self) -> list[asyncio.Task[Any]]:
        return [task for task in self._running.values() if task is not None]

    def unfinished(self) -> list[RunKey]:
        """Runs still going or cut off. A cut-off job may have ended or moved on since: act on
        it only while its enqueue_seq is unchanged."""
        return sorted(self._interrupted | set(self._running))


async def gated(
    ctx: dict[str, Any], job_id: str, enqueue_seq: int, work: Callable[[], Awaitable[None]]
) -> None:
    """Run a task's work through this worker's gate (built in on_startup)."""
    gate: RunGate = ctx["gate"]
    await gate.run(job_id, enqueue_seq, work)
