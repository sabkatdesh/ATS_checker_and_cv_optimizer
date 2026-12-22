"""What every job run has around its work: the claim, the heartbeat and the cancel watcher.

A heartbeat that finds the job is no longer the run's (the reaper re-queued it, or something
else ended it) sets `RunScope.lost`. Only the part of a run inside `RunScope.owned` is stopped by
that: the LLM work. The finishers are never cut off, since the run's own finish also makes the
job "not running" while its session write and settlement are still to come; a finisher of a run
that really lost its job loses the CAS on `enqueue_seq` or status and changes nothing.
"""

import asyncio
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any

import structlog

from app.container import Container
from app.ports.jobs import JobRow
from app.ports.llm import CancelToken
from app.services.job_finish import finish_cancelled, finish_failed
from app.workers.cancel_watch import watch_cancel
from app.workers.heartbeat import heartbeat_loop

_log = structlog.get_logger("jobs")


OnClaim = Callable[[JobRow], None]


class RunLost(Exception):  # noqa: N818 - a signal for the run, never leaves it
    """The job is no longer this run's: stop, end nothing and settle nothing."""


@dataclass(frozen=True)
class RunScope:
    """What `supervised` hands to a run's work."""

    token: CancelToken  # set when the user asked to stop
    lost: asyncio.Event = field(default_factory=asyncio.Event)

    async def owned[T](self, work: Coroutine[Any, Any, T]) -> T:
        """`work`'s result; once the job is lost, `work` is cancelled and RunLost raised."""
        task = asyncio.create_task(work)
        lost = asyncio.create_task(self.lost.wait())
        try:
            await asyncio.wait({task, lost}, return_when=asyncio.FIRST_COMPLETED)
            if self.lost.is_set():
                raise RunLost
            return task.result()
        finally:  # also on a hard abort: `work` never outlives the run
            task.cancel()
            lost.cancel()
            await asyncio.gather(task, lost, return_exceptions=True)


async def claim(
    c: Container, job_id: str, enqueue_seq: int, on_claim: OnClaim | None = None
) -> JobRow | None:
    """The job, now running here. None: a ghost or stale delivery, or its attempts are used up
    (then it is failed). `on_claim` is told of every claim this call won."""
    job = await asyncio.to_thread(c.jobs.claim, job_id, enqueue_seq, c.job_clock.now())
    if job is None:
        _log.info("job.claim_lost", job_id=job_id)
        return None
    if on_claim is not None:
        on_claim(job)
    if job.attempt > c.settings.queue.max_attempts:
        await finish_failed(c, job, "MAX_ATTEMPTS", if_seq=job.enqueue_seq)
        return None
    return job


async def supervised(
    c: Container,
    job: JobRow,
    work: Callable[[RunScope], Awaitable[None]],
    *,
    cooperative: bool = True,
) -> None:
    """Run `work` with the heartbeat and (when cooperative) the cancel watcher beside it."""
    scope = RunScope(CancelToken())
    queue = c.settings.queue
    beat = heartbeat_loop(c, job.id, job.enqueue_seq, queue.heartbeat_s, on_lost=scope.lost.set)
    helpers = [asyncio.create_task(beat)]
    if cooperative:
        watch = watch_cancel(c, job.id, scope.token, queue.cancel_watch_s, queue.cancel_db_poll_s)
        helpers.append(asyncio.create_task(watch))
    try:
        await work(scope)
    except RunLost:
        _log.warning("job.run_lost", job_id=job.id, enqueue_seq=job.enqueue_seq)
    except asyncio.CancelledError:
        # A hard abort (enforce_cancel) or a shutdown: only a stop the user asked for is
        # confirmed here; anything else is the shutdown's or the reaper's to decide. Nothing
        # may replace the CancelledError: Arq must record an abort, not a failure.
        try:
            await asyncio.shield(_confirm_if_cancelling(c, job))
        except Exception as exc:
            _log.error("job.abort_finish_failed", job_id=job.id, error_type=type(exc).__name__)
        raise
    finally:
        for helper in helpers:
            helper.cancel()
        await asyncio.gather(*helpers, return_exceptions=True)


async def _confirm_if_cancelling(c: Container, job: JobRow) -> None:
    current = await asyncio.to_thread(c.jobs.get_any, job.id)
    if current is not None and current.status == "cancelling":
        await finish_cancelled(c, current, if_seq=job.enqueue_seq)
