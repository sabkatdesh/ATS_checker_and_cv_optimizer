"""Starting a generation as a queued job: queue check, one start transaction, then enqueue.

The request never waits on the pipeline; a worker runs the job. Order:
1. ping the queue (down: nothing is written);
2. one transaction under the user lock: concurrency cap, hourly creation limit, daily cap,
   session `queued`, reservation, job `queued` and marked enqueued;
3. enqueue with the seq the job was stored with. If that fails and the job is still queued, it
   is abandoned (failed, key cleared), the hold released and the session failed, then the error
   is raised. If the job is no longer queued (a worker claimed it: the enqueue reached Redis
   after all) or its state is unknown, the start stands and the reply is a normal 202; the
   worker or the reaper owns the job from there.
"""

import asyncio
from dataclasses import dataclass
from functools import partial
from typing import Any

import structlog

from app.container import Container
from app.domain.common import uuid7
from app.ports.credits import NewJob, NewSession
from app.ports.jobs import FIRST_SEQ
from app.ports.queue import QueueUnavailable

_log = structlog.get_logger("jobs")


@dataclass(frozen=True)
class StartResult:
    session_id: str
    job_id: str
    price: int
    balance: int  # left to spend right after the hold


async def start_generation(
    c: Container,
    user_id: str,
    new: NewSession,
    price: int,
    idem_key: str,
    *,
    never_paid: bool | None = None,
) -> StartResult:
    """`never_paid` as just read for this start; None reads it. Raises QueueUnavailable,
    ConcurrencyLimited, CreationRateLimited and the credit errors."""
    if new.user_id != user_id:
        raise ValueError("the session belongs to another user")
    await c.queue.ping()
    credits = c.credits_service
    job_id = uuid7()
    job = NewJob(job_id=job_id, idempotency_key=idem_key, now=c.job_clock.now())
    held = await asyncio.to_thread(credits.start, new, job, never_paid=never_paid)
    # Committed: a failure here abandons the still-queued job (and raises), or else leaves the
    # job to its worker or the reaper and the start stands.
    try:
        await c.queue.enqueue("generate", job_id, enqueue_seq=FIRST_SEQ)
    except Exception as exc:
        args = (c, user_id, new.session_id, job_id, held.reservation_id, enqueue_error_code(exc))
        if await asyncio.to_thread(_abandon, *args):
            raise
    return StartResult(new.session_id, job_id, price, held.available)


def enqueue_error_code(exc: Exception) -> str:
    return "QUEUE_UNAVAILABLE" if isinstance(exc, QueueUnavailable) else "ENQUEUE_FAILED"


def abandon_job(c: Container, job_id: str, code: str) -> bool:
    """Fail a job whose enqueue failed; True when done. Only a still-queued job is abandoned
    (the CAS matches `queued` alone), and its idempotency key is cleared so a retry with the
    same key can insert a new job. False: a worker claimed it, or the DB could not be reached
    and the reaper will enqueue it again; either way the start stands."""
    _log.warning("job.enqueue_failed", job_id=job_id, error_code=code)
    try:
        now = c.job_clock.now()
        fields: dict[str, Any] = {"error_code": code, "idempotency_key": None, "input": None}
        abandoned = c.jobs.transition(job_id, "abandon", now, **fields)
    except Exception as exc:
        _log.error("job.abandon_failed", step="job", error_type=type(exc).__name__)
        return False
    if abandoned is None:
        _log.info("job.enqueue_failed_but_claimed", job_id=job_id)
        return False
    return True


def _abandon(
    c: Container, user_id: str, session_id: str, job_id: str, reservation_id: str, code: str
) -> bool:
    """Undo a start whose enqueue failed: the job, its hold and its session."""
    if not abandon_job(c, job_id, code):
        return False
    steps = (
        ("release", partial(c.credits_service.release, reservation_id)),
        ("session", partial(c.sessions.transition, user_id, session_id, "queued", None, "failed")),
    )
    for step, run in steps:
        try:
            run()
        except Exception as exc:  # the reaper releases holds of terminal jobs
            _log.error("job.abandon_failed", step=step, error_type=type(exc).__name__)
    return True
