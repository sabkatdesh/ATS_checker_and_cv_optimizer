"""Cooperative cancel: watch the job's cancel flag and set the run's CancelToken.

The Redis flag is read every `every_s`. Postgres (`jobs.cancel_requested_at`, or a job already
`cancelling`) is read every `db_every_s` too: it is the only source while Redis is down, and it
still holds a request whose flag a Redis flush or restart lost.
"""

import asyncio
from typing import Protocol

import structlog

from app.ports.jobs import JobsRepo
from app.ports.llm import CancelToken
from app.ports.progress import BusUnavailable, ProgressBus
from app.workers.heartbeat import Sleep

_log = structlog.get_logger("jobs")


class WatchContext(Protocol):
    @property
    def jobs(self) -> JobsRepo: ...

    @property
    def bus(self) -> ProgressBus: ...


async def _flag(c: WatchContext, job_id: str) -> bool | None:
    """The Redis flag; None when Redis cannot be reached."""
    try:
        return await c.bus.is_cancelled(job_id)
    except BusUnavailable:
        return None
    except Exception as exc:
        _log.warning("job.cancel_flag_failed", job_id=job_id, error_type=type(exc).__name__)
        return None


async def _requested_in_db(c: WatchContext, job_id: str) -> bool:
    try:
        row = await asyncio.to_thread(c.jobs.get_any, job_id)
    except Exception as exc:
        _log.warning("job.cancel_poll_failed", job_id=job_id, error_type=type(exc).__name__)
        return False
    return row is not None and (row.cancel_requested_at is not None or row.status == "cancelling")


async def watch_cancel(
    c: WatchContext,
    job_id: str,
    token: CancelToken,
    every_s: float = 1.0,
    db_every_s: float = 5.0,
    *,
    sleep: Sleep = asyncio.sleep,
) -> None:
    """Return once a cancel is seen (after setting `token`), or when `token` is already set."""
    since_db = db_every_s  # the first poll reads Postgres too
    while not token.is_cancelled:
        flagged = await _flag(c, job_id)
        if not flagged and since_db >= db_every_s:
            since_db = 0.0
            flagged = await _requested_in_db(c, job_id)
        if flagged:
            _log.info("job.cancel_seen", job_id=job_id)
            token.cancel()
            return
        await sleep(every_s)
        since_db += every_s
