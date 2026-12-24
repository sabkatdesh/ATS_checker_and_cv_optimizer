"""Reaper rules for jobs that stopped moving: stale runs, lost deliveries, expiry, forced stops.

Attempts are per phase: a resume resets `attempt` to 0, so each stretch between two pauses may
lose its worker once (`max_attempts` = 2) before the job fails with WORKER_LOST.

The wait of a queued job is counted from `heartbeat_at`, which a resume and a requeue set to
their own time (a claim overwrites it); a job never claimed has none and waits since
`created_at`. So an answer given hours after the start does not time out at once.
"""

import asyncio
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable
from datetime import datetime, timedelta
from functools import partial
from typing import Any

import structlog

from app.container import Container
from app.domain.jobs.events import WarningData
from app.observability.alerts import alert, alert_warning
from app.ports.jobs import JobRow
from app.ports.queue import TaskName, arq_job_id
from app.services.generation import COVER_LETTER_OPTIONS, pause_of
from app.services.job_events import emit
from app.services.job_finish import finish_cancelled, finish_expired, finish_failed
from app.services.job_resume import decline_cover_letter
from app.services.render_prune import prune_renders

_log = structlog.get_logger("reaper")
_MISSING_AFTER = timedelta(seconds=60)  # an enqueue in flight is not a lost delivery


async def each(
    rule: str, jobs: Iterable[JobRow], act: Callable[[JobRow], Awaitable[str | None]]
) -> Counter[str]:
    """Count what `act` did to each job; one job's error does not stop the others."""
    counts: Counter[str] = Counter()
    for job in jobs:
        try:
            done = await act(job)
        except Exception as exc:  # never the exception text
            _log.error("reaper.job_failed", rule=rule, job_id=job.id, error_type=type(exc).__name__)
            done = "errors"
        if done is not None:
            counts[done] += 1
    return counts


def task_for(job: JobRow) -> TaskName:
    """The task the job was on: a pending reply in `input` names its resume."""
    if job.kind == "import_profile":
        return "import_profile"
    if job.kind == "cover_letter":
        return "cover_letter"
    reply = job.input or {}
    if "reply" in reply:
        return "resume"
    return "resume_cover_letter" if "tone" in reply or "decline" in reply else "generate"


async def stale(ctx: dict[str, Any]) -> Counter[str]:
    """R1: the worker stopped beating. Try once more from the checkpoint, then give up."""
    c: Container = ctx["c"]
    before = c.job_clock.now() - timedelta(seconds=c.settings.queue.stale_after_s)
    jobs = await asyncio.to_thread(c.jobs.stale_running, before)
    return await each("stale", jobs, partial(_stale, c))


async def _stale(c: Container, job: JobRow) -> str | None:
    if job.status == "cancelling":
        return await _cancel(c, job)
    if job.attempt < c.settings.queue.max_attempts:
        return await requeue(c, job)
    if not await finish_failed(c, job, "WORKER_LOST"):
        return None
    alert("job.worker_lost", job_id=job.id)
    return "worker_lost"


async def requeue(c: Container, job: JobRow, *, burn_attempt: bool = True) -> str | None:
    """Queue a running job again. burn_attempt=False (a worker shutting down, which is nobody's
    failure) also takes the claim's attempt back.

    The same UPDATE moves the seq, so from then on the run it was taken from can end nothing;
    the delivery carries the seq the UPDATE returned (see SEQ_BUMPING_EVENTS)."""
    now = c.job_clock.now()
    fields: dict[str, Any] = {"heartbeat_at": now, "enqueued_at": now}
    if not burn_attempt:
        fields["attempt"] = max(0, job.attempt - 1)
    cas = partial(c.jobs.transition, job.id, "requeue", now, if_seq=job.enqueue_seq, **fields)
    row = await asyncio.to_thread(cas)
    if row is None:
        return None
    if row.cancel_requested_at is not None:  # a stop landed since the read: honour it
        return await _cancel(c, row)
    try:
        warning = WarningData(code="RECONNECTING", message_key="warning.reconnecting")
        await emit(c, job.id, "warning", warning)
    except Exception as exc:
        _log.error("job.event_failed", job_id=job.id, type="warning", error_type=type(exc).__name__)
    # If this fails the job is queued without a delivery, and `queued` makes one.
    await c.queue.enqueue(task_for(row), row.id, enqueue_seq=row.enqueue_seq)
    return "requeued"


async def _enqueue_again(c: Container, job: JobRow) -> bool:
    seq = await asyncio.to_thread(c.jobs.reenqueue, job.id, job.enqueue_seq, c.job_clock.now())
    if seq is None:
        return False  # claimed, ended or re-enqueued by another reaper
    await c.queue.enqueue(task_for(job), job.id, enqueue_seq=seq)
    return True


async def queued(ctx: dict[str, Any]) -> Counter[str]:
    """R2: queued for too long, or the queue has lost the delivery."""
    c: Container = ctx["c"]
    now = c.job_clock.now()
    jobs = await asyncio.to_thread(c.jobs.queued_since, now - _MISSING_AFTER)
    return await each("queued", jobs, partial(_queued, c, now))


async def _queued(c: Container, now: datetime, job: JobRow) -> str | None:
    if job.cancel_requested_at is not None:  # requeued as it was being stopped
        return await _cancel(c, job)
    q = c.settings.queue
    since = job.heartbeat_at or job.created_at or now
    enqueued = job.enqueued_at or since
    if since < now - timedelta(seconds=q.queued_fail_after_s):
        timed_out = await finish_failed(c, job, "QUEUE_TIMEOUT", event="abandon")
        return "queue_timeout" if timed_out else None
    # A resume bumps the seq and enqueues just after its own write: `enqueued_at` is still the old
    # one until then, so the grace counts from `heartbeat_at` too.
    if job.heartbeat_at is not None and job.heartbeat_at > now - _MISSING_AFTER:
        return None
    # Asked first even for an old one: with Redis down this raises and nothing is counted.
    present = await c.queue.exists(arq_job_id(task_for(job), job.id, job.enqueue_seq))
    if present and enqueued >= now - timedelta(seconds=q.queued_reenqueue_after_s):
        return None
    if not await _enqueue_again(c, job):
        return None
    if enqueued - since >= _MISSING_AFTER:  # enqueued long after the wait began: not the first
        alert_warning("job.reenqueued_again", job_id=job.id)
    return "reenqueued"


async def expired(ctx: dict[str, Any]) -> Counter[str]:
    """R3: nobody answered in time. Unanswered questions end the job (the analysis fee stays);
    unanswered letter options finish the CV without the letter. The answer and the reaper race
    on the CAS from awaiting_input, so exactly one of them wins."""
    c: Container = ctx["c"]
    jobs = await asyncio.to_thread(c.jobs.awaiting_expired, c.job_clock.now())
    return await each("expired", jobs, partial(_expired, c))


async def _expired(c: Container, job: JobRow) -> str | None:
    if await asyncio.to_thread(_paused_kind, c, job) == COVER_LETTER_OPTIONS:
        return "letter_declined" if await decline_cover_letter(c, job) else None
    return "expired" if await finish_expired(c, job) else None


def _paused_kind(c: Container, job: JobRow) -> str | None:
    session = c.sessions.get(job.user_id, str(job.session_id))
    if session is not None and session.status == "awaiting_input":
        return session.awaiting_kind
    paused = pause_of(c.pipeline.get_state(str(job.session_id)))  # the session lost its kind
    return paused[0] if paused else None


async def cancelling(ctx: dict[str, Any]) -> Counter[str]:
    """R4: a stop that neither the worker nor enforce_cancel has landed."""
    c: Container = ctx["c"]
    before = c.job_clock.now() - timedelta(seconds=c.settings.queue.cancelling_force_after_s)
    jobs = await asyncio.to_thread(c.jobs.cancelling_since, before)
    return await each("cancelling", jobs, partial(_cancel, c))


async def _cancel(c: Container, job: JobRow) -> str | None:
    return "cancelled" if await finish_cancelled(c, job) else None


async def renders(ctx: dict[str, Any]) -> Counter[str]:
    """Once an hour: old preview renders are removed."""
    c = ctx["c"]
    now = c.job_clock.now()
    if now.minute != 0:
        return Counter()
    pruned = await asyncio.to_thread(prune_renders, c, now)
    return Counter(renders_pruned=pruned) if pruned else Counter()
