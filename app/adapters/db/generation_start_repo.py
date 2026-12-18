"""One transaction for a priced start: user lock, limit counts, session insert, reserve, job."""

import math
from datetime import datetime, timedelta
from typing import Any

from app.adapters.db import jobs_sql
from app.adapters.db.credit_errors import map_credit_errors
from app.adapters.db.credit_ops_repo import RESERVE_SQL
from app.adapters.db.errors import map_db_errors
from app.adapters.db.jobs_repo import insert_job
from app.adapters.db.session_repo import insert_session
from app.domain.credits.errors import DailyLimitReached
from app.domain.jobs.errors import ConcurrencyLimited, CreationRateLimited
from app.domain.jobs.status import CAP_COUNTED
from app.ports.credits import JobLimits, NewJob, NewSession
from app.ports.jobs import JobRow

# Held until the transaction ends, so two starts of one user cannot both pass the counts.
_USER_LOCK = "select pg_advisory_xact_lock(hashtextextended(%(user_id)s::text, 0))"
_COUNT_TODAY = (
    "select count(*) as n from public.cv_sessions where user_id = %(user_id)s "
    "and created_at >= %(day_start_utc)s and status <> 'failed'"
)
RATE_WINDOW = timedelta(hours=1)
# Postgres keeps microseconds: `created_at >= now - 1h + 1us` is the window (now - 1h, now],
# so a job leaves it exactly retry_after seconds after a refusal and the retry is admitted.
_TICK = timedelta(microseconds=1)


def rate_window_start(now: datetime) -> datetime:
    return now - RATE_WINDOW + _TICK


def _count(conn: Any, user_id: str, day_start_utc: datetime) -> int:
    params = {"user_id": user_id, "day_start_utc": day_start_utc}
    return int(conn.execute(_COUNT_TODAY, params).fetchone()["n"])


def rate_retry_after(oldest: datetime | None, now: datetime) -> int:
    """Seconds until the oldest job in the window leaves it; at least 1."""
    if oldest is None:
        return 1
    return max(1, math.ceil((oldest + RATE_WINDOW - now).total_seconds()))


def _check_job_limits(conn: Any, user_id: str, job: NewJob, limits: JobLimits) -> None:
    active = conn.execute(jobs_sql.COUNT_CAP, (user_id, sorted(CAP_COUNTED))).fetchone()
    if int(active["n"]) >= limits.concurrency_cap:
        raise ConcurrencyLimited(limits.concurrency_cap, 0)
    made = conn.execute(jobs_sql.CREATED_SINCE, (user_id, rate_window_start(job.now))).fetchone()
    if int(made["n"]) >= limits.creations_per_hour:
        retry = rate_retry_after(made["oldest"], job.now)
        raise CreationRateLimited(limits.creations_per_hour, retry)


def queued_job(new: NewSession, job: NewJob, reservation_id: str) -> JobRow:
    """The generate job row a start inserts."""
    return JobRow(
        id=job.job_id,
        session_id=new.session_id,
        user_id=new.user_id,
        kind="generate",
        status="queued",
        reservation_id=reservation_id,
        idempotency_key=job.idempotency_key,
        created_at=job.now,
    )


class PgGenerationStartRepo:
    def __init__(self, pool: Any) -> None:
        self._pool = pool

    def start(
        self,
        new: NewSession,
        amount: int,
        idem: str,
        daily_cap: int | None,
        day_start_utc: datetime,
        job: NewJob | None = None,
        limits: JobLimits | None = None,
    ) -> str:
        if job is not None and limits is None:
            raise ValueError("a job start needs its limits")
        reserve = {
            "user_id": new.user_id,
            "session_id": new.session_id,
            "amount": amount,
            "idem": idem,
        }
        with (
            map_credit_errors(required=amount),
            self._pool.connection() as conn,
            conn.transaction(),
        ):
            if daily_cap is not None or job is not None:
                conn.execute(_USER_LOCK, {"user_id": new.user_id})
            if job is not None and limits is not None:
                _check_job_limits(conn, new.user_id, job, limits)
            if daily_cap is not None and _count(conn, new.user_id, day_start_utc) >= daily_cap:
                raise DailyLimitReached(daily_cap, 0)
            insert_session(
                conn,
                new.user_id,
                new.session_id,
                jd_text=new.jd_text,
                source_cv=new.source_cv,
                options=new.options,
                template_id=new.template_id,
                paid_tier=new.paid_tier,
                price_credits=new.price_credits,
                status="running" if job is None else "queued",
            )
            reservation_id = str(conn.execute(RESERVE_SQL, reserve).fetchone()["id"])
            if job is not None:
                insert_job(conn, queued_job(new, job, reservation_id))
        return reservation_id

    def count_today(self, user_id: str, day_start_utc: datetime) -> int:
        with map_db_errors(), self._pool.connection() as conn:
            return _count(conn, user_id, day_start_utc)
