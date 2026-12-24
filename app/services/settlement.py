"""Settle a session's reservation by how its generation ended.

Callers write the terminal status first and settle second: a crash between the two leaves a
hold on a finished session, which the ledger check finds, and never a charge for a result
the user did not get.
"""

import structlog

from app.container import Container
from app.domain.credits.errors import AlreadySettled
from app.domain.credits.refund_policy import Outcome, Progress, capture_amount
from app.observability.alerts import alert
from app.ports.credits import ReservationRow

_log = structlog.get_logger("credits")


def reservation_of(
    c: Container, user_id: str, session_id: str, reservation_id: str | None
) -> ReservationRow | None:
    """The named hold; without a name, the session's newest (jobs from before they kept it)."""
    if reservation_id is None:
        return c.credit_ops.open_reservation(user_id, session_id)
    return c.credit_ops.reservation(user_id, reservation_id)


def settle_session(
    c: Container,
    user_id: str,
    session_id: str,
    outcome: Outcome,
    progress: Progress,
    *,
    undelivered: int = 0,
    reservation_id: str | None = None,
) -> int | None:
    """The captured credits; None when nothing was settled now. Never raises: a run that has
    ended has nobody to report to, and the first settlement wins."""
    try:
        reservation = reservation_of(c, user_id, session_id, reservation_id)
        if reservation is None:  # a session from before credits were reserved
            return None
        if reservation.status != "held":
            _log.info("credits.already_settled", session_id=session_id)
            return None
        capture = capture_amount(
            reservation.amount,
            outcome,
            progress,
            c.pricing.refunds,
            undelivered=undelivered,
        )
        c.credit_ops.settle(reservation.id, capture, f"settle:{reservation.id}")
        return capture
    except AlreadySettled:
        _log.info("credits.already_settled", session_id=session_id)
    except Exception as exc:
        alert(
            "credits.settle_failed",
            session_id=session_id,
            outcome=outcome,
            error_type=type(exc).__name__,
        )
    return None
