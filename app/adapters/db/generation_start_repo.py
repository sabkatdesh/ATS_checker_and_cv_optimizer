"""A priced start: one read of what it is checked with, then one call that stores it."""

from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from app.adapters.db.credit_errors import map_credit_errors
from app.adapters.db.errors import map_db_errors
from app.adapters.db.job_limits import rate_retry_after, rate_window_start
from app.adapters.db.jobs_repo import job_json
from app.adapters.db.one_shot import autocommit
from app.domain.credits.errors import DailyLimitReached
from app.domain.jobs.errors import ConcurrencyLimited, CreationRateLimited
from app.domain.jobs.status import CAP_COUNTED
from app.ports.account import AccountRow
from app.ports.credits import JobLimits, NewJob, NewSession, StartContext, Started
from app.ports.jobs import FIRST_SEQ, JobRow
from app.ports.repositories import JsonDict, is_uuid

_COUNT_TODAY = (
    "select count(*) as n from public.cv_sessions where user_id = %(user_id)s "
    "and created_at >= %(day_start_utc)s and status <> 'failed'"
)
_CONTEXT = (
    "select (select m.cv_data from public.master_profiles m "
    "where m.user_id = %(user_id)s and m.is_default) as cv_data, "
    "exists (select 1 from public.master_profiles m "
    "where m.user_id = %(user_id)s and m.is_default) as has_profile, "
    "coalesce((select p.never_paid from public.profiles p "
    "where p.user_id = %(user_id)s), true) as never_paid, "
    "(select p.terms_version from public.profiles p "
    "where p.user_id = %(user_id)s) as terms_version, "
    "(select p.delete_after from public.profiles p "
    "where p.user_id = %(user_id)s) as delete_after, "
    "(select jsonb_object_agg(t.id, t.tier) from public.templates t where t.is_active) as tiers"
)
# Lock, limits, session, hold and job in one transaction: see the function.
_START = (
    "select outcome, reservation::text as reservation, available, oldest "
    "from public.start_generation(%(user_id)s, %(session)s, %(amount)s, %(idem)s, "
    "%(daily_cap)s, %(day_start_utc)s, %(job)s, %(cap_statuses)s, %(concurrency_cap)s, "
    "%(per_hour)s, %(window_start)s)"
)


def queued_job(new: NewSession, job: NewJob, reservation_id: str | None) -> JobRow:
    """The generate job row a start inserts, marked enqueued with the first delivery's seq."""
    return JobRow(
        id=job.job_id,
        session_id=new.session_id,
        user_id=new.user_id,
        kind="generate",
        status="queued",
        enqueue_seq=FIRST_SEQ,
        reservation_id=reservation_id,
        idempotency_key=job.idempotency_key,
        created_at=job.now,
        enqueued_at=job.now,
    )


def _session_json(new: NewSession, status: str) -> Jsonb:
    return Jsonb(
        {
            "id": new.session_id,
            "status": status,
            "jd_text": new.jd_text,
            "source_cv": new.source_cv,
            "options": new.options,
            "template_id": new.template_id,
            "paid_tier": new.paid_tier,
            "price_credits": new.price_credits,
        }
    )


def _job_params(new: NewSession, job: NewJob | None, limits: JobLimits | None) -> JsonDict:
    if job is None or limits is None:
        return dict.fromkeys(("job", "cap_statuses", "concurrency_cap", "per_hour", "window_start"))
    return {
        "job": job_json(queued_job(new, job, None)),  # the function fills the reservation in
        "cap_statuses": sorted(CAP_COUNTED),
        "concurrency_cap": limits.concurrency_cap,
        "per_hour": limits.creations_per_hour,
        "window_start": rate_window_start(job.now),
    }


class PgGenerationStartRepo:
    def __init__(self, pool: Any) -> None:
        self._pool = pool

    def context(self, user_id: str) -> StartContext:
        with map_db_errors(), autocommit(self._pool) as conn:
            row = conn.execute(_CONTEXT, {"user_id": user_id}).fetchone()
        profile = {**(row["cv_data"] or {}), "user_id": user_id} if row["has_profile"] else None
        account = AccountRow(row["terms_version"], row["delete_after"])
        return StartContext(profile, bool(row["never_paid"]), dict(row["tiers"] or {}), account)

    def start(
        self,
        new: NewSession,
        amount: int,
        idem: str,
        daily_cap: int | None,
        day_start_utc: datetime,
        job: NewJob | None = None,
        limits: JobLimits | None = None,
    ) -> Started:
        if job is not None and limits is None:
            raise ValueError("a job start needs its limits")
        if not is_uuid(new.session_id):
            raise ValueError("session_id must be a canonical UUID")
        params = {
            "user_id": new.user_id,
            "session": _session_json(new, "running" if job is None else "queued"),
            "amount": amount,
            "idem": idem,
            "daily_cap": daily_cap,
            "day_start_utc": day_start_utc,
            **_job_params(new, job, limits),
        }
        with map_credit_errors(required=amount), autocommit(self._pool) as conn:
            row = conn.execute(_START, params).fetchone()
        outcome = row["outcome"]
        if outcome == "concurrency" and limits is not None:
            raise ConcurrencyLimited(limits.concurrency_cap, 0)
        if outcome == "rate" and limits is not None and job is not None:
            retry_after = rate_retry_after(row["oldest"], job.now)
            raise CreationRateLimited(limits.creations_per_hour, retry_after)
        if outcome == "daily" and daily_cap is not None:
            raise DailyLimitReached(daily_cap, 0)
        if outcome != "started":
            raise RuntimeError("unknown start outcome")
        return Started(row["reservation"], int(row["available"]))

    def count_today(self, user_id: str, day_start_utc: datetime) -> int:
        params = {"user_id": user_id, "day_start_utc": day_start_utc}
        with map_db_errors(), self._pool.connection() as conn:
            return int(conn.execute(_COUNT_TODAY, params).fetchone()["n"])
