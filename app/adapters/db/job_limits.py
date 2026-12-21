"""The hourly job-creation limit, checked under the user's lock in the creating transaction."""

import math
from datetime import datetime, timedelta
from typing import Any

from app.adapters.db import jobs_sql
from app.domain.jobs.errors import CreationRateLimited

# Held until the transaction ends, so two starts of one user cannot both pass the counts.
USER_LOCK = "select pg_advisory_xact_lock(hashtextextended(%(user_id)s::text, 0))"
RATE_WINDOW = timedelta(hours=1)
# Postgres keeps microseconds: `created_at >= now - 1h + 1us` is the window (now - 1h, now],
# so a job leaves it exactly retry_after seconds after a refusal and the retry is admitted.
_TICK = timedelta(microseconds=1)


def rate_window_start(now: datetime) -> datetime:
    return now - RATE_WINDOW + _TICK


def rate_retry_after(oldest: datetime | None, now: datetime) -> int:
    """Seconds until the oldest job in the window leaves it; at least 1."""
    if oldest is None:
        return 1
    return max(1, math.ceil((oldest + RATE_WINDOW - now).total_seconds()))


def refuse_over_limit(made: int, oldest: datetime | None, per_hour: int, now: datetime) -> None:
    if made >= per_hour:
        raise CreationRateLimited(per_hour, rate_retry_after(oldest, now))


def check_creation_rate(conn: Any, user_id: str, now: datetime, per_hour: int) -> None:
    """Every kind of job counts. Raises CreationRateLimited."""
    made = conn.execute(jobs_sql.CREATED_SINCE, (user_id, rate_window_start(now))).fetchone()
    refuse_over_limit(int(made["n"]), made["oldest"], per_hour, now)
