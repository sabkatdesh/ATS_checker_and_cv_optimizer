"""The running job's liveness beat: `jobs.heartbeat_at` every `every_s`, until cancelled."""

import asyncio
from collections.abc import Awaitable, Callable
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
    c: HeartbeatContext, job_id: str, every_s: float, *, sleep: Sleep = asyncio.sleep
) -> None:
    """Beat until cancelled. The claim stamped the first beat, so this one sleeps first.

    A failed beat is logged (ids and the error type only) and the loop carries on: missing a
    few beats is harmless, the reaper only acts after `stale_after_s`.
    """
    while True:
        await sleep(every_s)
        try:
            await asyncio.to_thread(c.jobs.heartbeat, job_id, c.job_clock.now())
        except Exception as exc:
            _log.warning("job.heartbeat_failed", job_id=job_id, error_type=type(exc).__name__)
