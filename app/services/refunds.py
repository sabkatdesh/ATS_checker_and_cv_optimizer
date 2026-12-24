"""What Stop would return now, and what an ended run did return. Read only."""

from app.container import Container
from app.domain.credits.refund_policy import capture_amount
from app.domain.jobs.events import RefundData
from app.domain.jobs.status import TERMINAL
from app.ports.credits import ReservationRow
from app.ports.jobs import JobRow
from app.services.job_finish import persisted_progress
from app.services.job_settle import LETTER


def _reservation(c: Container, job: JobRow) -> ReservationRow | None:
    """The job's own hold: a session may carry later ones (a letter ordered afterwards)."""
    if job.reservation_id is None:
        return None
    return c.credit_ops.reservation(job.user_id, job.reservation_id)


def refund_now(c: Container, job: JobRow) -> RefundData | None:
    """What a Stop pressed now would keep and return; None once the job has ended."""
    held = _reservation(c, job)
    if job.status in TERMINAL or held is None or held.status != "held":
        return None
    if job.kind == LETTER:  # nothing is delivered before the end
        return RefundData(captured=0, released=held.amount)
    kept = capture_amount(held.amount, "cancelled", persisted_progress(job), c.pricing.refunds)
    return RefundData(captured=kept, released=held.amount - kept)


def settled_refund(c: Container, job: JobRow) -> RefundData | None:
    """What the settlement kept and returned; None while the hold is open."""
    held = _reservation(c, job)
    if held is None or held.status == "held":
        return None
    return RefundData(captured=held.captured, released=held.amount - held.captured)
