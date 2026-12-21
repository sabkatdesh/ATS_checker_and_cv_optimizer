"""How many heavy runs (generate, resume, resume_cover_letter, import_profile) go at once.

Arq gets one slot more than `max_runs`, so the reaper cron and enforce_cancel always find one.
That only holds if a run waiting for its turn does not sit in a slot: with every run slot taken
the delivery is put back (Arq's Retry, not claimed, no attempt used) and comes again after
BUSY_DEFER_S. Heavy runs never exceed `max_runs`, which also keeps concurrent renders within
the render pool's workers.

The gate also knows which runs this worker has not finished, for graceful_shutdown: the ones
still going, and the ones cut off (Arq cancels its tasks on a signal before on_shutdown).
A claim is told apart by the job's `started_at`: Arq may deliver one seq again, so after a
cut-off another worker can be running the job under the very same enqueue_seq.
"""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

import structlog
from arq.worker import Retry

from app.container import Container
from app.ports.jobs import JobRow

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
        self._claims: dict[RunKey, datetime | None] = {}  # started_at of this worker's claims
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
                if key not in self._interrupted:
                    self._claims.pop(key, None)

    def claimed(self, job: JobRow) -> None:
        """This worker's claim of a delivery won."""
        self._claims[(job.id, job.enqueue_seq)] = job.started_at

    def owns(self, job: JobRow) -> bool:
        """The job is running (or stopping) and the claim it runs under is this worker's."""
        started = self._claims.get((job.id, job.enqueue_seq))
        live = job.status in ("running", "cancelling")
        return live and started is not None and started == job.started_at

    def drain(self) -> None:
        """Start no more runs."""
        self.draining = True

    def tasks(self) -> list[asyncio.Task[Any]]:
        return [task for task in self._running.values() if task is not None]

    def unfinished(self) -> list[RunKey]:
        """Runs still going or cut off. A cut-off job may have ended or moved on since: act on
        it only while this gate `owns` its row."""
        return sorted(self._interrupted | set(self._running))

    def interrupted(self) -> list[RunKey]:
        return sorted(self._interrupted)

    def forget(self, key: RunKey) -> None:
        """A cut-off run that is no longer this worker's to hand over."""
        self._interrupted.discard(key)
        if key not in self._running:
            self._claims.pop(key, None)


async def prune_interrupted(c: Container, gate: RunGate) -> None:
    """Forget the cut-off runs whose job has ended or moved on since. Never raises."""
    for key in gate.interrupted():
        try:
            job = await asyncio.to_thread(c.jobs.get_any, key[0])
        except Exception as exc:  # looked at again after the next run, or at shutdown
            _log.warning("worker.prune_failed", job_id=key[0], error_type=type(exc).__name__)
            continue
        if job is None or job.enqueue_seq != key[1] or not gate.owns(job):
            gate.forget(key)


async def gated(
    ctx: dict[str, Any], job_id: str, enqueue_seq: int, work: Callable[[], Awaitable[None]]
) -> None:
    """Run a task's work through this worker's gate (built in on_startup). After each run the
    gate's list of cut-off runs is brought up to date, so it cannot grow for ever."""
    gate: RunGate = ctx["gate"]
    await gate.run(job_id, enqueue_seq, work)
    await prune_interrupted(ctx["c"], gate)
