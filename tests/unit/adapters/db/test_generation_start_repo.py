"""PgGenerationStartRepo: one transaction, lock then count then insert then reserve."""

from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from app.adapters.db.generation_start_repo import PgGenerationStartRepo
from app.domain.credits.errors import DailyLimitReached, InsufficientCredits
from app.domain.jobs.errors import ConcurrencyLimited, CreationRateLimited
from app.ports.credits import JobLimits, NewJob, NewSession
from tests.fakes.recording_pool import (
    RecordingConnection,
    RecordingPool,
    _Cursor,
    assert_user_scoped,
)

UID = "11111111-1111-1111-1111-111111111111"
SID = "22222222-2222-2222-2222-222222222222"
DAY = datetime(2026, 12, 13, 18, tzinfo=UTC)
NEW = NewSession(
    user_id=UID,
    session_id=SID,
    jd_text="jd",
    source_cv={"full_name": "A"},
    options={"cover_letter": False},
    template_id="classic",
    paid_tier="standard",
    price_credits=8,
)


def _steps(pool):
    names = []
    for sql, _ in pool.log:
        for marker, name in (
            ("pg_advisory_xact_lock", "lock"),
            ("count(*)", "count"),
            ("insert into public.cv_sessions", "insert"),
            ("credits_reserve", "reserve"),
        ):
            if marker in sql:
                names.append(name)
                break
        else:
            names.append(sql)
    return names


def _start(pool, cap=5):
    return PgGenerationStartRepo(pool).start(NEW, 8, f"reserve:{SID}", cap, DAY)


def test_capped_start_runs_in_one_transaction():
    pool = RecordingPool(rows=[{"n": 4, "id": "res-1"}])
    assert _start(pool) == "res-1"
    assert _steps(pool) == ["begin", "lock", "count", "insert", "reserve", "commit"]
    params = [p for _, p in pool.log[1:-1]]
    assert params[1] == {"user_id": UID, "day_start_utc": DAY}
    assert (params[2]["paid_tier"], params[2]["price_credits"]) == ("standard", 8)
    assert params[3] == {
        "user_id": UID,
        "session_id": SID,
        "amount": 8,
        "idem": f"reserve:{SID}",
    }


def test_uncapped_start_skips_the_lock_and_count():
    pool = RecordingPool(rows=[{"id": "res-1"}])
    _start(pool, cap=None)
    assert _steps(pool) == ["begin", "insert", "reserve", "commit"]


def test_at_the_cap_nothing_is_inserted():
    pool = RecordingPool(rows=[{"n": 5}])
    with pytest.raises(DailyLimitReached) as e:
        _start(pool)
    assert e.value.limit == 5
    assert _steps(pool) == ["begin", "lock", "count", "rollback"]


def test_insufficient_credits_rolls_back_the_session_insert():
    class Refusing(RecordingConnection):
        def execute(self, sql, params=None):
            cursor = super().execute(sql, params)
            if "credits_reserve" in sql:
                raise psycopg.errors.RaiseException("INSUFFICIENT_CREDITS")
            return cursor

    pool = RecordingPool(rows=[{"n": 0}])
    pool.connection_class = Refusing
    with pytest.raises(InsufficientCredits) as e:
        _start(pool)
    assert e.value.required == 8
    assert _steps(pool) == ["begin", "lock", "count", "insert", "reserve", "rollback"]


def test_count_today_excludes_failed_sessions():
    pool = RecordingPool(rows=[{"n": 3}])
    assert PgGenerationStartRepo(pool).count_today(UID, DAY) == 3
    sql, params = pool.log[0]
    assert "status <> 'failed'" in sql
    assert "created_at >= %(day_start_utc)s" in sql
    assert params == {"user_id": UID, "day_start_utc": DAY}
    assert_user_scoped(sql)


# --- with a job: caps and the job insert share the transaction (M6 Task 6) ------------------

JID = "33333333-3333-3333-3333-333333333333"
NOW = datetime(2026, 12, 18, 12, tzinfo=UTC)
IDEM = "start-attempt-1"
JOB = NewJob(job_id=JID, idempotency_key=IDEM, now=NOW)
LIMITS = JobLimits(concurrency_cap=2, creations_per_hour=10)


def _job_steps(pool):
    names = []
    for sql, _ in pool.log:
        for marker, name in (
            ("pg_advisory_xact_lock", "lock"),
            ("kind = 'generate' and status = ANY", "cap"),
            ("min(created_at)", "rate"),
            ("from public.cv_sessions", "daily"),
            ("insert into public.cv_sessions", "insert"),
            ("credits_reserve", "reserve"),
            ("insert into public.jobs", "job"),
        ):
            if marker in sql:
                names.append(name)
                break
        else:
            names.append(sql)
    return names


def _start_job(pool, cap=5):
    repo = PgGenerationStartRepo(pool)
    return repo.start(NEW, 8, f"reserve:{SID}", cap, DAY, job=JOB, limits=LIMITS)


def test_job_start_checks_limits_and_inserts_the_job_in_one_transaction():
    pool = RecordingPool(rows=[{"n": 0, "oldest": None, "id": "res-1"}])
    assert _start_job(pool) == "res-1"
    assert _job_steps(pool) == [
        "begin",
        "lock",
        "cap",
        "rate",
        "daily",
        "insert",
        "reserve",
        "job",
        "commit",
    ]
    assert_user_scoped(pool.log[4][0])  # the daily count
    assert_user_scoped(pool.log[5][0])  # the session insert
    cap_sql, cap_params = pool.log[2]
    assert "user_id = %s" in cap_sql
    assert cap_params == (UID, ["cancelling", "queued", "running"])
    rate_sql, rate_params = pool.log[3]
    assert "user_id = %s" in rate_sql and "created_at >= %s" in rate_sql
    assert rate_params == (UID, NOW - timedelta(hours=1) + timedelta(microseconds=1))
    assert pool.log[5][1]["status"] == "queued"
    job_sql, job_values = pool.log[7]
    assert "user_id" in job_sql
    assert job_values[:5] == [JID, SID, UID, "generate", "queued"]
    assert "res-1" in job_values and IDEM in job_values and NOW in job_values


def test_job_start_locks_an_uncapped_user_and_skips_only_the_daily_count():
    pool = RecordingPool(rows=[{"n": 0, "oldest": None, "id": "res-1"}])
    _start_job(pool, cap=None)
    assert _job_steps(pool) == [
        "begin",
        "lock",
        "cap",
        "rate",
        "insert",
        "reserve",
        "job",
        "commit",
    ]


def test_at_the_concurrency_cap_nothing_is_written():
    pool = RecordingPool(rows=[{"n": 2, "oldest": None}])
    with pytest.raises(ConcurrencyLimited) as e:
        _start_job(pool)
    assert (e.value.limit, e.value.retry_after_s) == (2, 0)
    assert _job_steps(pool) == ["begin", "lock", "cap", "rollback"]


def test_over_the_creation_rate_retry_after_is_when_the_oldest_leaves_the_hour():
    oldest = NOW - timedelta(minutes=50, seconds=30)

    class Counts(RecordingConnection):
        def execute(self, sql, params=None):
            self.log.append((sql, params))
            n = 10 if "min(created_at)" in sql else 0
            return _Cursor([{"n": n, "oldest": oldest}], 1)

    pool = RecordingPool()
    pool.connection_class = Counts
    with pytest.raises(CreationRateLimited) as e:
        _start_job(pool)
    assert (e.value.limit, e.value.retry_after_s) == (10, 9 * 60 + 30)
    assert _job_steps(pool) == ["begin", "lock", "cap", "rate", "rollback"]


def test_a_job_without_limits_is_refused():
    with pytest.raises(ValueError):
        PgGenerationStartRepo(RecordingPool()).start(NEW, 8, "k", None, DAY, job=JOB)
