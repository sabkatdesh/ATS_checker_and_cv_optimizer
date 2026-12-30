"""PgGenerationStartRepo: one statement per call, and what each outcome becomes."""

from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from app.adapters.db.errors import DbConflict
from app.adapters.db.generation_start_repo import PgGenerationStartRepo
from app.domain.credits.errors import DailyLimitReached, InsufficientCredits
from app.domain.jobs.errors import ConcurrencyLimited, CreationRateLimited
from app.ports.account import AccountRow
from app.ports.credits import JobLimits, NewJob, NewSession, StartContext, Started
from tests.fakes.recording_pool import RecordingConnection, RecordingPool, assert_user_scoped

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


JID = "33333333-3333-3333-3333-333333333333"
NOW = datetime(2026, 12, 18, 12, 0, 0, 123456, tzinfo=UTC)
IDEM = "start-attempt-1"
JOB = NewJob(job_id=JID, idempotency_key=IDEM, now=NOW)
LIMITS = JobLimits(concurrency_cap=2, creations_per_hour=10)
STARTED = {"outcome": "started", "reservation": "res-1", "available": 12, "oldest": None}


def _start(pool, cap=5, job=JOB, limits=LIMITS):
    repo = PgGenerationStartRepo(pool)
    return repo.start(NEW, 8, f"reserve:{SID}", cap, DAY, job=job, limits=limits)


def _refused(**row):
    return RecordingPool(rows=[{**STARTED, "reservation": None, "available": None, **row}])


def test_a_start_is_one_statement():
    pool = RecordingPool(rows=[STARTED])
    assert _start(pool) == Started("res-1", 12)
    ((sql, params),) = pool.log
    assert "from public.start_generation(" in sql
    assert (params["user_id"], params["amount"], params["idem"]) == (UID, 8, f"reserve:{SID}")
    assert (params["daily_cap"], params["day_start_utc"]) == (5, DAY)
    assert (params["concurrency_cap"], params["per_hour"]) == (2, 10)
    assert params["cap_statuses"] == ["cancelling", "queued", "running"]
    assert params["window_start"] == NOW - timedelta(hours=1) + timedelta(microseconds=1)
    assert params["session"].obj == {
        "id": SID,
        "status": "queued",
        "jd_text": "jd",
        "source_cv": {"full_name": "A"},
        "options": {"cover_letter": False},
        "template_id": "classic",
        "paid_tier": "standard",
        "price_credits": 8,
    }


def test_the_job_is_stored_as_enqueued_with_the_first_seq():
    pool = RecordingPool(rows=[STARTED])
    _start(pool, cap=None)
    params = pool.log[0][1]
    job = params["job"].obj
    assert (job["id"], job["session_id"], job["user_id"]) == (JID, SID, UID)
    assert (job["kind"], job["status"], job["enqueue_seq"]) == ("generate", "queued", 1)
    assert job["idempotency_key"] == IDEM
    assert job["created_at"] == job["enqueued_at"] == "2026-12-18T12:00:00.123456+00:00"
    assert params["daily_cap"] is None


def test_a_start_without_a_job_asks_for_no_job_limits():
    pool = RecordingPool(rows=[STARTED])
    _start(pool, job=None, limits=None)
    params = pool.log[0][1]
    assert params["session"].obj["status"] == "running"
    assert params["job"] is params["concurrency_cap"] is params["per_hour"] is None


def test_at_the_concurrency_cap():
    with pytest.raises(ConcurrencyLimited) as e:
        _start(_refused(outcome="concurrency"))
    assert (e.value.limit, e.value.retry_after_s) == (2, 0)


def test_over_the_creation_rate_retry_after_is_when_the_oldest_leaves_the_hour():
    oldest = NOW - timedelta(minutes=50, seconds=30)
    with pytest.raises(CreationRateLimited) as e:
        _start(_refused(outcome="rate", oldest=oldest))
    assert (e.value.limit, e.value.retry_after_s) == (10, 9 * 60 + 30)


def test_at_the_daily_cap():
    with pytest.raises(DailyLimitReached) as e:
        _start(_refused(outcome="daily"))
    assert e.value.limit == 5


def test_an_unknown_outcome_is_not_a_start():
    with pytest.raises(RuntimeError):
        _start(_refused(outcome="other"))


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (psycopg.errors.RaiseException("INSUFFICIENT_CREDITS"), InsufficientCredits),
        (psycopg.errors.UniqueViolation("jobs_user_id_idempotency_key"), DbConflict),
    ],
)
def test_database_rejections_are_mapped(raised, expected):
    class Refusing(RecordingConnection):
        def execute(self, sql, params=None):
            raise raised

    pool = RecordingPool()
    pool.connection_class = Refusing
    with pytest.raises(expected) as e:
        _start(pool)
    if expected is InsufficientCredits:
        assert e.value.required == 8


def test_a_job_without_limits_is_refused():
    pool = RecordingPool()
    with pytest.raises(ValueError):
        _start(pool, limits=None)
    assert pool.log == []


def test_count_today_excludes_failed_sessions():
    pool = RecordingPool(rows=[{"n": 3}])
    assert PgGenerationStartRepo(pool).count_today(UID, DAY) == 3
    sql, params = pool.log[0]
    assert "status <> 'failed'" in sql
    assert "created_at >= %(day_start_utc)s" in sql
    assert params == {"user_id": UID, "day_start_utc": DAY}
    assert_user_scoped(sql)


def _context(**row) -> StartContext:
    stored = {"never_paid": True, "tiers": {"classic": "standard"}}
    stored |= {"terms_version": None, "delete_after": None, **row}
    pool = RecordingPool(rows=[stored])
    found = PgGenerationStartRepo(pool).context(UID)
    ((sql, params),) = pool.log
    assert params == {"user_id": UID} and sql.count("user_id = %(user_id)s") == 5
    assert "where t.is_active" in sql
    return found


def test_context_is_one_read():
    found = _context(has_profile=True, cv_data={"full_name": "A", "user_id": "old"})
    profile = {"full_name": "A", "user_id": UID}
    assert found == StartContext(profile, True, {"classic": "standard"}, AccountRow())


def test_context_without_a_profile_or_templates():
    assert _context(has_profile=False, cv_data=None, tiers=None) == StartContext(
        None, True, {}, AccountRow()
    )
    assert _context(has_profile=True, cv_data=None).profile == {"user_id": UID}
