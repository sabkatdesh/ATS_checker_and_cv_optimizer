"""The hourly job-creation limit. The counting is in the SQL functions that create jobs
(start_generation, create_limited_job), under the user's lock and in their transaction."""

import math
from datetime import datetime, timedelta

from app.domain.jobs.errors import CreationRateLimited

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
