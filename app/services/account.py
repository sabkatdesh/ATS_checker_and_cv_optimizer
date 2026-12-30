"""Terms, deletion requests and the purge of accounts whose date has passed."""

from collections.abc import Callable
from datetime import datetime, timedelta

import structlog

from app.domain.terms import TERMS_VERSION
from app.observability.alerts import alert
from app.ports.account import AccountRepo

_log = structlog.get_logger("account")

REAUTH_S = 300
PURGE_BATCH = 5
PURGE_CANDIDATES = 50  # so accounts that keep failing do not hold up the rest


class ReauthRequired(Exception):
    """The sign-in is too old for something that cannot be undone."""


class JobRunning(Exception):
    """A CV is being made: it has credits on hold."""


def accept_terms(repo: AccountRepo, user_id: str, now: datetime) -> None:
    repo.accept_terms(user_id, TERMS_VERSION, now)


def request_deletion(
    repo: AccountRepo, user_id: str, signed_in_at: int | None, now: datetime, *, grace_days: int
) -> datetime:
    if signed_in_at is None or now.timestamp() - signed_in_at > REAUTH_S:
        raise ReauthRequired
    if repo.has_active_job(user_id):
        raise JobRunning
    after = now + timedelta(days=grace_days)
    repo.set_deletion(user_id, after)
    return after


def cancel_deletion(repo: AccountRepo, user_id: str) -> None:
    repo.set_deletion(user_id, None)


def purge_due(repo: AccountRepo, purge: Callable[[str], object], now: datetime) -> tuple[int, int]:
    """(purged, failed). A failed one keeps its date, so the next pass tries again."""
    purged = failed = 0
    for user_id in repo.due_for_deletion(now, PURGE_CANDIDATES):
        if purged == PURGE_BATCH:
            break
        try:
            purge(user_id)
            purged += 1
        except Exception as exc:  # the type only
            _log.warning("account.purge_failed", error_type=type(exc).__name__)
            failed += 1
    if failed:
        alert("account.purge_failed", count=failed)
    return purged, failed
