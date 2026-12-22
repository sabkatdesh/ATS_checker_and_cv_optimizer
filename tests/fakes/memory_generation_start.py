"""In-memory GenerationStartRepo on the fake sessions, ledger and jobs."""

import threading
from collections.abc import Callable
from datetime import UTC, datetime

from app.adapters.db.generation_start_repo import queued_job
from app.adapters.db.job_limits import rate_window_start, refuse_over_limit
from app.domain.credits.errors import DailyLimitReached
from app.domain.jobs.errors import ConcurrencyLimited
from app.ports.credits import JobLimits, NewJob, NewSession, StartContext, Started
from tests.fakes.memory_credit_ops import MemoryCreditOps
from tests.fakes.memory_jobs_repo import MemoryJobsRepo
from tests.fakes.memory_session_repos import MemorySessionRepo


class MemoryGenerationStart:
    """One lock stands in for the advisory lock; a refused reserve removes the session."""

    def __init__(
        self,
        sessions: MemorySessionRepo,
        credit_ops: MemoryCreditOps,
        jobs: MemoryJobsRepo | None = None,
    ) -> None:
        self._sessions, self._credit_ops = sessions, credit_ops
        self._jobs = jobs if jobs is not None else MemoryJobsRepo()
        self._lock = threading.Lock()
        # FakeBackend reads its other fakes here.
        self.read_context: Callable[[str], StartContext] = lambda uid: StartContext(None, True, {})
        self.clock: Callable[[], datetime] = lambda: datetime.now(UTC)

    def context(self, user_id: str) -> StartContext:
        return self.read_context(user_id)

    def count_today(self, user_id: str, day_start_utc: datetime) -> int:
        return sum(
            r["user_id"] == user_id and r["status"] != "failed" and r["created_at"] >= day_start_utc
            for r in self._sessions.rows.values()
        )

    def _check_job_limits(self, user_id: str, job: NewJob, limits: JobLimits) -> None:
        if self._jobs.count_cap(user_id) >= limits.concurrency_cap:
            raise ConcurrencyLimited(limits.concurrency_cap, 0)
        made, oldest = self._jobs.created_since(user_id, rate_window_start(job.now))
        refuse_over_limit(made, oldest, limits.creations_per_hour, job.now)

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
        with self._lock:
            if job is not None and limits is not None:
                self._check_job_limits(new.user_id, job, limits)
            if daily_cap is not None and self.count_today(new.user_id, day_start_utc) >= daily_cap:
                raise DailyLimitReached(daily_cap, 0)
            self._sessions.create(
                new.user_id,
                new.session_id,
                jd_text=new.jd_text,
                source_cv=new.source_cv,
                options=new.options,
                template_id=new.template_id,
            )
            self._sessions.rows[new.session_id].update(
                paid_tier=new.paid_tier,
                price_credits=new.price_credits,
                created_at=self.clock(),
                status="running" if job is None else "queued",
            )
            try:
                reservation_id = self._credit_ops.reserve(new.user_id, new.session_id, amount, idem)
            except BaseException:
                del self._sessions.rows[new.session_id]
                raise
            if job is not None:
                self._jobs.insert(None, queued_job(new, job, reservation_id))
            balance, held = self._credit_ops.balance_of(new.user_id)
            return Started(reservation_id, balance - held)
