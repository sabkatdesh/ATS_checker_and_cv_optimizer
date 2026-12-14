"""Settle a session's reservation by how its generation ended.

Callers write the terminal status first and settle second: a crash between the two leaves a
hold on a finished session, which the ledger check finds, and never a charge for a result
the user did not get.
"""

import sentry_sdk
import structlog

from app.container import Container
from app.domain.credits.errors import AlreadySettled
from app.domain.credits.refund_policy import Outcome, Progress, capture_amount

_log = structlog.get_logger("credits")


def settle_session(
    c: Container,
    user_id: str,
    session_id: str,
    outcome: Outcome,
    progress: Progress,
    *,
    cover_letter_undelivered: bool = False,
) -> int | None:
    """The captured credits; None when nothing was settled now. Never raises: a run that has
    ended has nobody to report to, and the first settlement wins."""
    try:
        reservation = c.credit_ops.open_reservation(user_id, session_id)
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
            undelivered=c.pricing.options.cover_letter if cover_letter_undelivered else 0,
        )
        c.credit_ops.settle(reservation.id, capture, f"settle:{reservation.id}")
        return capture
    except AlreadySettled:
        _log.info("credits.already_settled", session_id=session_id)
    except Exception as exc:
        _log.error(
            "credits.settle_failed",
            session_id=session_id,
            outcome=outcome,
            error_type=type(exc).__name__,
        )
        sentry_sdk.capture_message("credits.settle_failed", level="error")
    return None
