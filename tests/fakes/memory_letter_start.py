"""In-memory LetterStartRepo on the fake ledger and jobs."""

import threading
from dataclasses import replace

from app.adapters.db.job_limits import rate_window_start, refuse_over_limit
from app.domain.jobs.errors import LetterInProgress
from app.ports.credits import Started
from app.ports.jobs import JobRow
from tests.fakes.memory_credit_ops import MemoryCreditOps
from tests.fakes.memory_jobs_repo import MemoryJobsRepo


class MemoryLetterStart:
    def __init__(self, credit_ops: MemoryCreditOps, jobs: MemoryJobsRepo) -> None:
        self._credit_ops, self._jobs = credit_ops, jobs
        self._lock = threading.Lock()

    def start(self, job: JobRow, amount: int, per_hour: int) -> Started:
        assert job.created_at is not None and job.session_id is not None  # noqa: S101
        with self._lock:
            last = self._jobs.letter_for_session(job.user_id, job.session_id)
            if last is not None and last.status in ("queued", "running", "cancelling"):
                raise LetterInProgress
            made, oldest = self._jobs.created_since(job.user_id, rate_window_start(job.created_at))
            refuse_over_limit(made, oldest, per_hour, job.created_at)
            reservation = self._credit_ops.reserve(
                job.user_id, job.session_id, amount, f"reserve:letter:{job.id}"
            )
            self._jobs.insert(None, replace(job, reservation_id=reservation))
            balance, held = self._credit_ops.balance_of(job.user_id)
            return Started(reservation, balance - held)
