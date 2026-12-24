"""Reaper rules that repair what a crash split apart, and prune what is no longer needed.

A finisher writes the job, then its session, then the settlement. A crash in between leaves an
ended job with an open session (`sessions`) or with a held reservation (`orphans`).
"""

import asyncio
from collections import Counter
from datetime import timedelta
from functools import partial
from typing import Any

import structlog

from app.container import Container
from app.domain.credits.refund_policy import Outcome, Progress
from app.domain.sessions.status import TERMINAL_STATUSES
from app.observability.alerts import alert
from app.ports.jobs import JobRow
from app.services.generation import pause_of
from app.services.job_finish import (
    DELIVERY_LOST,
    SESSION_ENDED,
    finish_session_ended,
    persisted_progress,
)
from app.services.job_settle import LETTER, settle_letter
from app.services.settlement import settle_session
from app.services.terminal import drop_checkpoints, finish_session
from app.workers.reaper_rules import each

_log = structlog.get_logger("reaper")
_SETTLE_GRACE_S = 300  # a finisher that has just ended a job is about to settle it


async def sessions(ctx: dict[str, Any]) -> Counter[str]:
    """Make a session agree with its job. Never settles a job that had already ended."""
    c: Container = ctx["c"]
    now = c.job_clock.now()
    ended_before = now - timedelta(seconds=_SETTLE_GRACE_S)
    alive_before = now - timedelta(seconds=c.settings.queue.stale_after_s)
    jobs = await asyncio.to_thread(c.jobs.session_mismatches, ended_before, alive_before)
    return await each("sessions", jobs, partial(_session, c))


async def _session(c: Container, job: JobRow) -> str | None:
    if job.status != "awaiting_input":
        return await asyncio.to_thread(_close_session, c, job)
    session = await asyncio.to_thread(c.sessions.get, job.user_id, str(job.session_id))
    if session is None:
        return None
    if session.status in TERMINAL_STATUSES:
        return "jobs_closed" if await finish_session_ended(c, job) else None
    return await asyncio.to_thread(_restore_pause, c, job, session.status)


def _close_session(c: Container, job: JobRow) -> str | None:
    session_id = str(job.session_id)
    session = c.sessions.get(job.user_id, session_id)
    if session is None or session.status in TERMINAL_STATUSES:
        return None
    # The result of a success goes with the session write: without it nothing was delivered.
    lost = job.status == "succeeded"
    status = "failed" if lost else job.status
    if not finish_session(
        c, job.user_id, session_id, expected=session.status, status=status, awaiting_kind=None
    ):
        return None
    if lost:
        c.jobs.set_error_code(job.id, DELIVERY_LOST, c.job_clock.now())
    return "sessions_closed"


def _restore_pause(c: Container, job: JobRow, session_status: str) -> str | None:
    """The user cannot answer while the session is not awaiting_input: show the pause again."""
    if job.expires_at is not None and job.expires_at <= c.job_clock.now():
        return None  # the expiry rule's
    paused = pause_of(c.pipeline.get_state(str(job.session_id)))
    if paused is None:
        _log.warning("reaper.pause_unknown", job_id=job.id)
        return None  # it ends at its expiry
    kind, fields = paused
    current = c.jobs.get_any(job.id)
    if current is None or current.status != "awaiting_input":
        return None
    values = {"status": "awaiting_input", "awaiting_kind": kind, **fields}
    ids = (job.user_id, str(job.session_id), session_status)
    return "sessions_restored" if c.sessions.update_if_status(*ids, **values) else None


async def orphans(ctx: dict[str, Any]) -> Counter[str]:
    """R5: settle the hold of a job that ended without settling, by how it ended."""
    c: Container = ctx["c"]
    before = c.job_clock.now() - timedelta(seconds=_SETTLE_GRACE_S)
    jobs = await asyncio.to_thread(c.jobs.terminal_with_held_reservation, before)
    seen: set[str] = ctx.get("reaper_seen", set())
    ids = {job.id for job in jobs}
    for job_id in sorted(ids & seen):  # the last pass could not settle it either
        alert("credits.orphan_hold_repeats", job_id=job_id)
    seen.clear()
    seen.update(ids)
    return await each("orphans", jobs, partial(_settle_orphan, c))


async def _settle_orphan(c: Container, job: JobRow) -> str | None:
    return await asyncio.to_thread(_settle, c, job)


def _settle(c: Container, job: JobRow) -> str | None:
    if job.kind == LETTER:
        return "settled" if settle_letter(c, job, _letter_ending(c, job)) else None
    if job.session_id is None:
        return None
    outcome, progress, undelivered = _ending(c, job)
    captured = settle_session(
        c,
        job.user_id,
        job.session_id,
        outcome,
        progress,
        undelivered=undelivered,
        reservation_id=job.reservation_id,
    )
    return None if captured is None else "settled"


def _letter_ending(c: Container, job: JobRow) -> Outcome:
    if job.status != "succeeded" or job.error_code is not None:
        return "failed"
    session = c.sessions.get(job.user_id, str(job.session_id))
    delivered = session is not None and session.cover_letter_text is not None
    return "succeeded" if delivered else "failed"


def _ending(c: Container, job: JobRow) -> tuple[Outcome, Progress, int]:
    """(outcome, progress, credits for undelivered parts). A success is charged only as far as the
    session shows the user got it."""
    progress = persisted_progress(job)
    if job.error_code == SESSION_ENDED:  # closed by finish_session_ended, not by the user
        return "failed", progress, 0
    if job.status == "cancelled":
        return "cancelled", progress, 0
    if job.status == "expired":
        return "expired", progress, 0
    if job.status == "succeeded":
        session = c.sessions.get(job.user_id, str(job.session_id))
        if session is not None and session.status == "succeeded":
            letter = session.cover_letter_text or session.cover_letter_pdf_path
            paid = bool(session.options.get("cover_letter"))
            # A session finished before the column existed records only the missing letter.
            missing = c.pricing.options.cover_letter if paid and not letter else 0
            return "succeeded", "rewrite_started", max(session.undelivered_credits, missing)
        if session is not None and session.status == "ineligible":
            return "ineligible", "analysed", 0
    return "failed", progress, 0


async def stray_holds(ctx: dict[str, Any]) -> Counter[str]:
    """R5: a hold no job owns will never be settled: give it back and say so."""
    c: Container = ctx["c"]
    return await asyncio.to_thread(_release_strays, c)


def _release_strays(c: Container) -> Counter[str]:
    counts: Counter[str] = Counter()
    holds = c.ledger_audit.stuck_holds(_SETTLE_GRACE_S)
    if not holds:
        return counts
    session_ids = [h.session_id for h in holds if h.session_id is not None]
    jobs = c.jobs.for_holds([h.reservation_id for h in holds], session_ids)
    owned = {j.reservation_id for j in jobs}
    with_job = {j.session_id for j in jobs if j.session_id is not None}
    for hold in holds:
        if hold.reservation_id in owned or hold.session_id in with_job:
            continue  # the job rules settle it
        try:
            c.credits_service.release(hold.reservation_id)
        except Exception as exc:
            _log.error(
                "reaper.release_failed",
                reservation_id=hold.reservation_id,
                error_type=type(exc).__name__,
            )
            counts["errors"] += 1
            continue
        alert("credits.stray_hold_released", reservation_id=hold.reservation_id)
        counts["released"] += 1
    return counts


async def events(ctx: dict[str, Any]) -> Counter[str]:
    """R6: progress events are only for replay."""
    c: Container = ctx["c"]
    before = c.job_clock.now() - timedelta(days=c.settings.queue.events_retention_d)
    return _counted("events_pruned", await asyncio.to_thread(c.job_events.prune, before))


async def results(ctx: dict[str, Any]) -> Counter[str]:
    """R6: an import result nobody fetched."""
    c: Container = ctx["c"]
    now = c.job_clock.now()
    before = now - timedelta(hours=c.settings.queue.import_result_ttl_h)
    return _counted("results_cleared", await asyncio.to_thread(c.jobs.clear_results, before, now))


async def checkpoints(ctx: dict[str, Any]) -> Counter[str]:
    """R6: the checkpoints a finisher could not delete. Older leftovers are for
    scripts/prune_checkpoints.py; the window keeps this query small."""
    c: Container = ctx["c"]
    now = c.job_clock.now()
    since = now - timedelta(days=c.settings.queue.events_retention_d)
    before = now - timedelta(seconds=_SETTLE_GRACE_S)
    jobs = await asyncio.to_thread(c.jobs.with_leftover_checkpoints, since, before)
    dropped = [await asyncio.to_thread(drop_checkpoints, c, str(job.session_id)) for job in jobs]
    return _counted("checkpoints_dropped", sum(dropped))


def _counted(name: str, n: int) -> Counter[str]:
    return Counter({name: n}) if n else Counter()
