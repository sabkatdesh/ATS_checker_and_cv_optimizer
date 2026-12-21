"""Ending a job: the jobs compare-and-set decides, and only its winner settles.

Every finisher (the worker, enforce_cancel, the reaper) goes through here. Each one:
1. moves the job with `jobs.transition` (a CAS on its status); a None row means another
   finisher got there first, and this one changes nothing and returns False;
2. the winner mirrors the status on the session (the `finish_session` CAS, which also archives
   the summary and drops the checkpoints) and settles the reservation through `settle_session`,
   from the job's persisted `refund_progress`;
3. emits the terminal event (`done`, `error` or `cancelled`, with the refund).

A finisher acting for one run passes `if_seq`, the enqueue_seq that run claimed: once the reaper
has queued the job again under a new seq, the old run's CAS loses like any other lost race. The
reaper, enforce_cancel and the user's stop act on the row as it is and pass none.

Settling once is also guarded by the ledger (`settle:{reservation}` keys, held-only), so a
finisher racing a legacy path still cannot settle twice.
"""

import asyncio
from datetime import timedelta
from typing import Any, Literal, cast

import structlog
from pydantic import BaseModel

from app.container import Container
from app.domain.credits.refund_policy import Outcome, Progress
from app.domain.jobs.events import (
    CancelData,
    DoneData,
    ErrorData,
    QuestionData,
    QuestionItem,
    RefundData,
)
from app.domain.jobs.transitions import JobEvent
from app.domain.sessions.status import TERMINAL_STATUSES
from app.ports.jobs import REFUND_ORDER, JobRow
from app.ports.repositories import JsonDict
from app.services.finalize import SessionFinish
from app.services.job_events import emit
from app.services.settlement import settle_session
from app.services.terminal import finish_session

_log = structlog.get_logger("jobs")
DELIVERY_LOST = "DELIVERY_LOST"
SESSION_ENDED = "SESSION_ENDED"


async def _transition(
    c: Container, job: JobRow, event: JobEvent, if_seq: int | None = None, **fields: Any
) -> JobRow | None:
    # A resume's reply is spent once the run ends or pauses again.
    fields.setdefault("input", None)
    now = c.job_clock.now()
    return await asyncio.to_thread(c.jobs.transition, job.id, event, now, if_seq=if_seq, **fields)


def persisted_progress(row: JobRow) -> Progress:
    """The persisted high-water; an unknown value counts as none, in the user's favour."""
    value = row.refund_progress
    return cast(Progress, value) if value in REFUND_ORDER else "not_analysed"


def _settle(
    c: Container, row: JobRow, outcome: Outcome, progress: Progress, undelivered: bool
) -> RefundData | None:
    if row.session_id is None:
        return None
    reservation = c.credit_ops.open_reservation(row.user_id, row.session_id)
    captured = settle_session(
        c, row.user_id, row.session_id, outcome, progress, cover_letter_undelivered=undelivered
    )
    if captured is None or reservation is None:
        return None
    return RefundData(captured=captured, released=reservation.amount - captured)


def _mirror_and_settle(
    c: Container,
    row: JobRow,
    status: str,
    fields: dict[str, Any],
    outcome: Outcome,
    progress: Progress,
    undelivered: bool = False,
) -> tuple[RefundData | None, bool]:
    """(refund, delivered). Session status first, settlement second (a crash between leaves a
    hold, never a charge).

    The session write is a mirror: losing it (the session already ended) does not stop the
    settlement, which the job's CAS already awarded to this finisher. A success whose session
    write is lost never reached the user, so nothing is captured: if the write failed, the
    session is failed when it still can be; if the session had already ended, it stands."""
    delivered = row.session_id is None
    if row.session_id is not None:
        session = None
        try:
            session = c.sessions.get(row.user_id, row.session_id)
            if session is not None and session.status not in TERMINAL_STATUSES:
                delivered = finish_session(
                    c,
                    row.user_id,
                    row.session_id,
                    expected=session.status,
                    status=status,
                    awaiting_kind=None,
                    **fields,
                )
        except Exception as exc:
            _log.error("job.session_mirror_failed", job_id=row.id, error_type=type_name(exc))
            if outcome in ("succeeded", "ineligible"):
                _fail_undelivered(c, row, session.status if session else None)
    if outcome in ("succeeded", "ineligible") and not delivered:
        _log.warning("job.delivery_lost", job_id=row.id)
        outcome = "failed"
    return _settle(c, row, outcome, progress, undelivered), delivered


def _fail_undelivered(c: Container, row: JobRow, expected: str | None) -> None:
    if row.session_id is None or expected is None:
        return
    try:
        finish_session(
            c, row.user_id, row.session_id, expected=expected, status="failed", awaiting_kind=None
        )
    except Exception as exc:
        _log.error("job.session_mirror_failed", job_id=row.id, error_type=type_name(exc))


async def _emit(c: Container, job_id: str, kind: str, data: BaseModel) -> None:
    """The job has ended either way: a lost event is logged, the SSE replay shows the status."""
    try:
        await emit(c, job_id, kind, data)
    except Exception as exc:
        _log.error("job.event_failed", job_id=job_id, type=kind, error_type=type_name(exc))


def type_name(exc: BaseException) -> str:
    return type(exc).__name__


def _error(code: str, refund: RefundData | None) -> ErrorData:
    return ErrorData(code=code, message_key=f"error.{code.lower()}", refund=refund)


async def finish_succeeded(
    c: Container,
    job: JobRow,
    finish: SessionFinish | None = None,
    *,
    result: JsonDict | None = None,
    if_seq: int | None = None,
) -> bool:
    """The run finished: `finish` says how the session ends (succeeded or ineligible). A job
    without a session (an import) keeps its `result` on the row until it is fetched."""
    f = finish or SessionFinish("succeeded", "succeeded", "rewrite_started")
    kept = {"result": result} if result is not None else {}
    row = await _transition(c, job, "succeed", if_seq, **kept)
    if row is None:
        return False
    refund, delivered = await asyncio.to_thread(
        _mirror_and_settle,
        c,
        row,
        f.status,
        f.fields,
        f.outcome,
        f.progress,
        f.cover_letter_undelivered,
    )
    if delivered:
        await _emit(c, job.id, "done", DoneData(session_id=row.session_id, job_id=row.id))
        return True
    # The session never showed the result, so nothing was charged: the job stays `succeeded`
    # (it did its work) but carries the code, and the client is told it failed.
    try:
        await asyncio.to_thread(c.jobs.set_error_code, row.id, DELIVERY_LOST, c.job_clock.now())
    except Exception as exc:
        _log.error("job.error_code_failed", job_id=row.id, error_type=type_name(exc))
    await _emit(c, job.id, "error", _error(DELIVERY_LOST, refund))
    return True


async def finish_failed(
    c: Container,
    job: JobRow,
    code: str,
    finish: SessionFinish | None = None,
    *,
    event: Literal["fail", "abandon"] = "fail",
    if_seq: int | None = None,
) -> bool:
    """Our fault: the whole hold goes back (a `failed` outcome captures nothing).
    `abandon` only ends a job that is still queued, never one a worker has just claimed."""
    row = await _transition(c, job, event, if_seq, error_code=code)
    if row is None:
        return False
    fields = finish.fields if finish is not None else {}
    refund, _ = await asyncio.to_thread(
        _mirror_and_settle, c, row, "failed", fields, "failed", persisted_progress(row)
    )
    await _emit(c, job.id, "error", _error(code, refund))
    return True


async def finish_cancelled(c: Container, job: JobRow, *, if_seq: int | None = None) -> bool:
    """End a job as cancelled, whatever non-terminal status it is in.

    `cancelling` is confirmed. Otherwise `cancel` runs: from `queued` or `awaiting_input` it
    ends the job at once (that CAS is the win), from `running` it moves to `cancelling`, which
    is then confirmed. Each step is a CAS, so a racing finisher can still win in between."""
    row = await _transition(c, job, "confirm_cancel", if_seq)
    if row is None:
        now = c.job_clock.now()
        row = await _transition(c, job, "cancel", if_seq, cancel_requested_at=now)
        if row is None:
            return False
        if row.status != "cancelled":
            row = await _transition(c, job, "confirm_cancel", if_seq)
            if row is None:
                return False
    await settle_cancelled(c, row)
    return True


async def settle_cancelled(c: Container, row: JobRow) -> RefundData | None:
    """The rest of a cancel for a row the caller's own CAS has just moved to `cancelled`:
    mirror the session, settle from the row's progress, emit `cancelled`. Returns the refund."""
    refund, _ = await asyncio.to_thread(
        _mirror_and_settle, c, row, "cancelled", {}, "cancelled", persisted_progress(row)
    )
    await _emit(c, row.id, "cancelled", CancelData(refund=refund))
    return refund


async def finish_expired(c: Container, job: JobRow) -> bool:
    """Nobody answered the gap questions in time: keep the analysis fee."""
    row = await _transition(c, job, "expire")
    if row is None:
        return False
    refund, _ = await asyncio.to_thread(
        _mirror_and_settle, c, row, "expired", {}, "expired", persisted_progress(row)
    )
    await _emit(c, job.id, "error", _error("EXPIRED", refund))
    return True


async def finish_session_ended(c: Container, job: JobRow) -> bool:
    """A paused job whose session has already ended can never resume: end it, all back."""
    row = await _transition(c, job, "cancel", error_code=SESSION_ENDED)
    if row is None or row.status != "cancelled":
        return False
    refund = await asyncio.to_thread(_settle, c, row, "failed", persisted_progress(row), False)
    await _emit(c, job.id, "error", _error(SESSION_ENDED, refund))
    return True


async def pause(
    c: Container,
    job: JobRow,
    kind: str,
    questions: list[QuestionItem],
    session_fields: dict[str, Any] | None = None,
    *,
    if_seq: int | None = None,
) -> bool:
    """running -> awaiting_input until `gap_expiry_h` from now; the session mirrors the pause."""
    expires = c.job_clock.now() + timedelta(hours=c.settings.queue.gap_expiry_h)
    row = await _transition(c, job, "pause", if_seq, expires_at=expires)
    if row is None:
        return False
    if row.session_id is not None:
        args = (row.user_id, row.session_id, "running")
        fields = {"status": "awaiting_input", "awaiting_kind": kind, **(session_fields or {})}
        try:
            await asyncio.to_thread(c.sessions.update_if_status, *args, **fields)
        except Exception as exc:
            _log.error("job.session_mirror_failed", job_id=row.id, error_type=type_name(exc))
    data = QuestionData(questions=questions, expires_at=expires.isoformat())
    await _emit(c, job.id, "question", data)
    return True
