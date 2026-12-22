"""The running job's liveness beat: `jobs.heartbeat_at` every `every_s`, until cancelled.

The beat names the enqueue_seq its run claimed, so a run the reaper has replaced cannot keep the
new one looking alive. A beat that finds the job moved on (re-queued, ended, paused) reports it
through `on_lost`; it can be the run's own finish that moved it."""

import asyncio
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Protocol

import structlog

from app.ports.clock import Clock
from app.ports.jobs import JobsRepo

_log = structlog.get_logger("jobs")
Sleep = Callable[[float], Awaitable[None]]


class HeartbeatContext(Protocol):
    @property
    def jobs(self) -> JobsRepo: ...

    job_clock: Clock


async def heartbeat_loop(
    c: HeartbeatContext,
    job_id: str,
    enqueue_seq: int,
    every_s: float,
    *,
    on_lost: Callable[[], None] = lambda: None,
    sleep: Sleep = asyncio.sleep,
) -> None:
    """Beat until cancelled, or until the job is no longer this run's (then call `on_lost`). The
    claim stamped the first beat, so this one sleeps first.

    A failed beat is logged (ids and the error type only) and the loop carries on: missing a
    few beats is harmless, the reaper only acts after `stale_after_s`.
    """
    while True:
        await sleep(every_s)
        try:
            beat = partial(c.jobs.heartbeat, job_id, enqueue_seq, c.job_clock.now())
            alive = await asyncio.to_thread(beat)
        except Exception as exc:
            _log.warning("job.heartbeat_failed", job_id=job_id, error_type=type(exc).__name__)
            continue
        if not alive:
            on_lost()
            return
