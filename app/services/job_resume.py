"""Answering a paused generation: the same job goes back on the queue with the reply.

1. The job must be `awaiting_input` and not past `expires_at` (past it: SessionNotAwaitingInput,
   even before the reaper has expired it).
2. The `resume` CAS (awaiting_input -> queued) stores the reply in `jobs.input`, which is how it
   reaches the worker, and resets `attempt` (a job that pauses twice would otherwise run out of
   attempts on its third claim); only one request can win it.
3. The session mirrors awaiting_input -> queued, the seq is bumped and the task is enqueued.
4. An enqueue that fails puts the job back to waiting with the `unresume` CAS (queued only, so
   a worker that already claimed it keeps it) and raises QueueUnavailable. A job no longer queued
   when its seq is to be bumped (the reaper was faster, or a stop) is left as it is.

Nobody chose the cover letter's tone and length in time: `decline_cover_letter` (the reaper)
resumes the job the same way, with a reply that drops the letter.

A second submit of a reply that is already queued or running gets the same answer back.
"""

import asyncio
from dataclasses import dataclass
from functools import partial
from typing import Any, Literal

import structlog

from app.container import Container
from app.domain.jobs.errors import SessionNotAwaitingInput
from app.domain.sessions.status import TERMINAL_STATUSES
from app.ports.jobs import JobRow
from app.ports.queue import QueueUnavailable
from app.ports.repositories import SessionRow

_log = structlog.get_logger("jobs")

ResumeTask = Literal["resume", "resume_cover_letter"]
_KIND = {"resume": "questions", "resume_cover_letter": "cover_letter_options"}
_LIVE = ("queued", "running", "cancelling")


class NotWaiting(Exception):  # noqa: N818 - the legacy 400 "not waiting" answer
    """The session is not paused for this kind of input (and no reply of it is pending)."""


@dataclass(frozen=True)
class ResumeReply:
    job_id: str
    replayed: bool  # True: an earlier submit already resumed it


async def resume_job(
    c: Container, user_id: str, session: SessionRow, task: ResumeTask, reply: dict[str, Any]
) -> ResumeReply:
    """Raises NotWaiting, SessionNotAwaitingInput and QueueUnavailable."""
    job = await asyncio.to_thread(c.jobs.for_session, user_id, session.id)
    if job is None:
        raise NotWaiting
    paused = session.status == "awaiting_input" and session.awaiting_kind == _KIND[task]
    if job.status != "awaiting_input" or not paused:
        return _existing(job, session, task)
    now = c.job_clock.now()
    if job.expires_at is not None and now >= job.expires_at:
        raise SessionNotAwaitingInput
    if not await _resume(c, job, session.awaiting_kind, task, reply):
        # another request (a reply, a stop, the reaper) moved it first
        current = await asyncio.to_thread(c.jobs.get, user_id, job.id)
        fresh = await asyncio.to_thread(c.sessions.get, user_id, session.id)
        if current is None or fresh is None:
            raise NotWaiting
        return _existing(current, fresh, task)
    return ResumeReply(job.id, replayed=False)


async def decline_cover_letter(c: Container, job: JobRow) -> bool:
    """Finish a job paused at the letter options without the letter; False when it already
    moved on. Raises QueueUnavailable (the job is waiting again)."""
    kind = _KIND["resume_cover_letter"]
    return await _resume(c, job, kind, "resume_cover_letter", {"decline": True})


async def _resume(
    c: Container, job: JobRow, kind: str | None, task: ResumeTask, reply: dict[str, Any]
) -> bool:
    now, session_id = c.job_clock.now(), str(job.session_id)
    # A new phase: the attempts budget (max_attempts) counts claims since this resume, and the
    # wait in the queue is measured from heartbeat_at (see app/workers/reaper_rules.py).
    fields: dict[str, Any] = {"input": reply, "attempt": 0, "heartbeat_at": now}
    resume = partial(c.jobs.transition, job.id, "resume", now, **fields)
    row = await asyncio.to_thread(resume)
    if row is None:
        return False
    if not await asyncio.to_thread(
        c.sessions.transition, job.user_id, session_id, "awaiting_input", kind, "queued"
    ):
        _log.warning("job.resume_session_mirror_lost", job_id=job.id)
    await _enqueue(c, job.user_id, session_id, row, task, kind)
    return True


def _existing(job: JobRow, session: SessionRow, task: ResumeTask) -> ResumeReply:
    """A submit that cannot resume: the earlier resume's answer, or why not."""
    if job.status in _LIVE and job.input is not None and _matches(job, task):
        return ResumeReply(job.id, replayed=True)
    if "decline" in (job.input or {}):  # the time to choose the letter's options has passed
        raise SessionNotAwaitingInput
    if session.status in TERMINAL_STATUSES or job.status in ("cancelled", "expired"):
        raise SessionNotAwaitingInput
    raise NotWaiting


def _matches(job: JobRow, task: ResumeTask) -> bool:
    """The pending input is of this route's kind (answers carry `reply`, options a tone)."""
    keys = set(job.input or {})
    return ("reply" in keys) if task == "resume" else ("tone" in keys)


async def _enqueue(
    c: Container, user_id: str, session_id: str, row: JobRow, task: ResumeTask, kind: str | None
) -> None:
    try:
        seq = await asyncio.to_thread(c.jobs.mark_enqueued, row.id, c.job_clock.now())
        await c.queue.enqueue(task, row.id, enqueue_seq=seq)
    except QueueUnavailable:
        await asyncio.to_thread(_back_to_waiting, c, user_id, session_id, row.id, kind)
        raise
    except LookupError:
        # Stalled since the CAS, and no longer queued: the reaper delivered the reply and a
        # worker has it (its seq must stand), or a stop ended the job. The reply was taken.
        _log.info("job.resume_overtaken", job_id=row.id)


def _back_to_waiting(
    c: Container, user_id: str, session_id: str, job_id: str, kind: str | None
) -> None:
    """Undo the resume so the user can answer again. A lost CAS leaves the job to its worker
    (it was claimed after all) or to the reaper, which re-enqueues queued jobs."""
    try:
        now = c.job_clock.now()
        if c.jobs.transition(job_id, "unresume", now, input=None) is None:
            _log.info("job.unresume_lost", job_id=job_id)
            return
        c.sessions.update_if_status(
            user_id, session_id, "queued", status="awaiting_input", awaiting_kind=kind
        )
    except Exception as exc:
        _log.error("job.unresume_failed", job_id=job_id, error_type=type(exc).__name__)
