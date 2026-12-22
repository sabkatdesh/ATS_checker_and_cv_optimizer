"""Stop: the user's cancel request, and the hard abort that makes sure it lands.

`request_cancel` (the route) acts on the job's status:
- queued or awaiting_input: the `cancel` CAS ends the job at once and this request settles it
  (queued: nothing was done, all back; paused: by the persisted `refund_progress`);
- running: the CAS moves it to `cancelling` (the DB flag the worker's watcher reads), the Redis
  flag is raised (best effort, any error is only logged: the DB flag is the truth), a
  `cancelling` event is emitted and a deferred `enforce_cancel` is queued; the worker settles
  when its run stops;
- cancelling or cancelled: the current state again, nothing moves (a second press);
- any other ended status: JobNotCancellable. Unknown or another user's job: JobNotFound.

`enforce_cancel` (the deferred task) aborts the delivery through the queue. When the abort is
confirmed the runner's CancelledError path finishes the cancel; when the worker is dead (stale
heartbeat) nobody else will, so it finishes it here. Every end goes through `job_finish`, whose
jobs CAS lets exactly one finisher settle.
"""

import asyncio
from dataclasses import dataclass
from datetime import timedelta
from functools import partial

import structlog

from app.container import Container
from app.domain.jobs.errors import JobNotCancellable, JobNotFound
from app.domain.jobs.events import CancelData, RefundData
from app.domain.jobs.status import TERMINAL
from app.ports.jobs import JobRow
from app.ports.queue import QueueUnavailable, arq_job_id
from app.services.job_events import emit
from app.services.job_finish import finish_cancelled, settle_cancelled

_log = structlog.get_logger("jobs")
_ATTEMPTS = 3  # each lost CAS means the job moved on; read it again


@dataclass(frozen=True)
class CancelReply:
    status: str  # "cancelling" (the worker will stop) or "cancelled"
    refund: RefundData | None = None  # set when this request settled the job
    accepted: bool = False  # True: a running job was asked to stop now (HTTP 202)


async def request_cancel(c: Container, user_id: str, job_id: str) -> CancelReply:
    """Raises JobNotFound and JobNotCancellable."""
    for _ in range(_ATTEMPTS):
        job = await asyncio.to_thread(c.jobs.get, user_id, job_id)
        if job is None:
            raise JobNotFound
        if job.status in ("cancelling", "cancelled"):
            return CancelReply(job.status)
        if job.status in TERMINAL:
            raise JobNotCancellable
        now = c.job_clock.now()
        # new_only: a concurrent Stop that already moved it to `cancelling` makes this CAS lose,
        # so only one request signals the worker and queues the hard stop.
        cas = partial(c.jobs.request_cancel, user_id, job_id, now, new_only=True)
        row = await asyncio.to_thread(cas)
        if row is None:
            continue  # it ended or another Stop won meanwhile: read it again
        if row.status == "cancelled":  # it was queued or paused: this CAS won the settlement
            return CancelReply("cancelled", await settle_cancelled(c, row))
        await _signal_stop(c, row)
        return CancelReply("cancelling", accepted=True)
    raise JobNotCancellable


async def _signal_stop(c: Container, row: JobRow) -> None:
    """Tell the worker, then make sure the stop lands even if the worker ignores it."""
    queue = c.settings.queue
    try:
        await c.bus.set_cancel(row.id, queue.cancel_key_ttl_s)
    except Exception as exc:  # the DB flag is the truth: the watcher polls it too
        _log.warning("job.cancel_flag_failed", job_id=row.id, error_type=_name(exc))
    # Before the event, which is for show: the grace counts from the click.
    try:
        await c.queue.enqueue(
            "enforce_cancel", row.id, enqueue_seq=row.enqueue_seq, defer_s=queue.cancel_grace_s
        )
    except QueueUnavailable:
        # The reaper forces a cancelling job to cancelled after `cancelling_force_after_s`.
        _log.warning("job.enforce_cancel_enqueue_failed", job_id=row.id)
    try:
        await emit(c, row.id, "cancelling", CancelData())
    except Exception as exc:
        _log.error("job.event_failed", job_id=row.id, type="cancelling", error_type=_name(exc))


async def enforce_cancel(c: Container, job_id: str) -> None:
    """The hard stop, `cancel_grace_s` after the request. A no-op once the job has ended."""
    job = await asyncio.to_thread(c.jobs.get_any, job_id)
    if job is None or job.status != "cancelling":
        return
    try:
        stopped = await c.queue.abort(arq_job_id("generate", job.id, job.enqueue_seq))
    except QueueUnavailable:
        stopped = False
    current = await asyncio.to_thread(c.jobs.get_any, job_id)
    if current is None or current.status != "cancelling":
        return  # the runner finished it as the abort landed (or it ended some other way)
    if stopped or _heartbeat_stale(c, current):
        _log.info("job.cancel_enforced", job_id=job_id, aborted=stopped)
        await finish_cancelled(c, current)
    else:  # a live worker that did not stop in time: the reaper forces it later
        _log.warning("job.cancel_not_enforced", job_id=job_id)


def _heartbeat_stale(c: Container, job: JobRow) -> bool:
    stale_before = c.job_clock.now() - timedelta(seconds=c.settings.queue.stale_after_s)
    return job.heartbeat_at is None or job.heartbeat_at < stale_before


def _name(exc: BaseException) -> str:
    return type(exc).__name__
