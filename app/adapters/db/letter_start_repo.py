"""A letter order: the limit, the hold and the job in one transaction."""

from dataclasses import replace
from typing import Any

from psycopg.errors import UniqueViolation

from app.adapters.db import jobs_sql as q
from app.adapters.db.credit_errors import map_credit_errors
from app.adapters.db.credit_ops_repo import RESERVE_SQL
from app.adapters.db.job_limits import rate_retry_after, rate_window_start
from app.adapters.db.jobs_repo import job_json
from app.domain.jobs.errors import CreationRateLimited, LetterInProgress
from app.ports.credits import Started
from app.ports.jobs import JobRow

_LOCK = "select pg_advisory_xact_lock(hashtextextended(%s::text, 0))"
_AVAILABLE = (
    "select b.balance - b.held as available from public.credit_balances b where b.user_id = %s"
)


class PgLetterStartRepo:
    def __init__(self, pool: Any) -> None:
        self._pool = pool

    def start(self, job: JobRow, amount: int, per_hour: int) -> Started:
        if job.created_at is None:
            raise ValueError("a limited job needs created_at")
        hold = {
            "user_id": job.user_id,
            "session_id": job.session_id,
            "amount": amount,
            "idem": f"reserve:letter:{job.id}",
        }
        window = rate_window_start(job.created_at)
        with (
            map_credit_errors(required=amount),
            self._pool.connection() as conn,
            conn.transaction(),  # a refusal below also undoes the hold
        ):
            conn.execute(_LOCK, (job.user_id,))
            reservation = str(conn.execute(RESERVE_SQL, hold).fetchone()["id"])
            row = job_json(replace(job, reservation_id=reservation))
            try:
                made = conn.execute(q.CREATE_LIMITED, (job.user_id, row, per_hour, window))
                answer = made.fetchone()
            except UniqueViolation:  # jobs_one_active_letter_per_session
                raise LetterInProgress from None
            if not answer["created"]:
                retry_after = rate_retry_after(answer["oldest"], job.created_at)
                raise CreationRateLimited(per_hour, retry_after)
            left = conn.execute(_AVAILABLE, (job.user_id,)).fetchone()
        return Started(reservation, int(left["available"]))
