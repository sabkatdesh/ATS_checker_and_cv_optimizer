"""Settling the hold of a job that has ended: a generation by the refund rules, a letter whole."""

from app.container import Container
from app.domain.credits.errors import AlreadySettled
from app.domain.credits.refund_policy import Outcome, Progress
from app.domain.jobs.events import RefundData
from app.observability.alerts import alert
from app.ports.jobs import JobRow
from app.services.settlement import reservation_of, settle_session

LETTER = "cover_letter"


def settle_job(
    c: Container, job: JobRow, outcome: Outcome, progress: Progress, undelivered: int = 0
) -> RefundData | None:
    """What was kept and returned; None when nothing was settled now."""
    if job.kind == LETTER:
        return settle_letter(c, job, outcome)
    if job.session_id is None:
        return None
    held = reservation_of(c, job.user_id, job.session_id, job.reservation_id)
    captured = settle_session(
        c,
        job.user_id,
        job.session_id,
        outcome,
        progress,
        undelivered=undelivered,
        reservation_id=job.reservation_id,
    )
    if captured is None or held is None:
        return None
    return RefundData(captured=captured, released=held.amount - captured)


def handover_status(c: Container, job: JobRow, has_text: bool) -> str:
    """A letter job reads `succeeded` a moment before its letter is saved. Until the hold is
    settled it is still being written; with the hold returned and no letter, it failed."""
    if job.status != "succeeded" or has_text or job.reservation_id is None:
        return job.status
    held = c.credit_ops.reservation(job.user_id, job.reservation_id)
    if held is None:
        return job.status
    return "running" if held.status == "held" else "failed"


def settle_letter(c: Container, job: JobRow, outcome: Outcome) -> RefundData | None:
    """All of the price for a delivered letter, none of it otherwise. Never raises."""
    if job.reservation_id is None:
        return None
    try:
        held = c.credit_ops.reservation(job.user_id, job.reservation_id)
        if held is None or held.status != "held":
            return None
        kept = held.amount if outcome == "succeeded" else 0
        c.credit_ops.settle(held.id, kept, f"settle:{held.id}")
        return RefundData(captured=kept, released=held.amount - kept)
    except AlreadySettled:
        return None
    except Exception as exc:
        alert("credits.settle_failed", job_id=job.id, error_type=type(exc).__name__)
        return None
