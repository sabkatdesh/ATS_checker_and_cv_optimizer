"""Stopping a session (temporary until M6 jobs).

A live run is asked to stop and settles itself. Otherwise the request that wins the
compare-and-set on the status ends the session and settles it.
"""

from functools import partial

import structlog

from app.container import Container
from app.domain.credits.refund_policy import Outcome, Progress
from app.ports.repositories import JsonDict, SessionRow
from app.services.settlement import settle_session
from app.services.terminal import finish_session

_log = structlog.get_logger("pipeline")

Reply = tuple[int, JsonDict]
_ATTEMPTS = 3  # each lost compare-and-set means another request moved the session on


def _end(
    c: Container,
    user_id: str,
    session: SessionRow,
    status: str,
    outcome: Outcome,
    progress: Progress,
) -> Reply:
    """Settle and archive a session whose status this request has just written."""
    captured = settle_session(c, user_id, session.id, outcome, progress)
    returned = 0 if captured is None else (session.price_credits or 0) - captured
    try:
        finish_session(c, user_id, session.id, expected=status, status=status)
    except Exception as exc:  # the session has ended and is settled: only the archive is lost
        _log.warning("pipeline.cancel_archive_failed", error_type=type(exc).__name__)
    return 200, {"status": status, "credits_returned": returned}


def _cancel_paused(c: Container, user_id: str, session: SessionRow) -> Reply | None:
    kind = session.awaiting_kind
    if not c.sessions.transition(user_id, session.id, "awaiting_input", kind, "cancelled"):
        return None
    # The cover letter pause comes after the rewrite.
    progress: Progress = "rewrite_started" if kind == "cover_letter_options" else "analysed"
    return _end(c, user_id, session, "cancelled", "cancelled", progress)


def _cancel_running(c: Container, user_id: str, session: SessionRow) -> Reply | None:
    if c.pipeline.cancel_live(session.id):
        return 202, {"status": "cancelling"}
    # No run behind the row (a restart, or a run not started yet): nobody else will end it.
    fail = partial(c.sessions.transition, user_id, session.id, "running", None, "failed")
    won = c.active_runs.if_idle(session.id, fail)
    if won is None:  # past the graph and finishing: there is nothing left to stop
        return None
    return _end(c, user_id, session, "failed", "failed", "not_analysed") if won else None


def cancel_session(c: Container, user_id: str, session: SessionRow) -> Reply | None:
    """The response for a cancel; None when the session can no longer be cancelled."""
    current: SessionRow | None = session
    for _ in range(_ATTEMPTS):
        if current is None:
            break
        if current.status == "cancelled":
            return 200, {"status": "cancelled"}
        if current.status == "awaiting_input":
            reply = _cancel_paused(c, user_id, current)
        elif current.status == "running":
            reply = _cancel_running(c, user_id, current)
        else:
            break
        if reply is not None:
            return reply
        current = c.sessions.get(user_id, session.id)
    return None
