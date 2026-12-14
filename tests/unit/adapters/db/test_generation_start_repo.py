"""PgGenerationStartRepo: one transaction, lock then count then insert then reserve."""

from datetime import UTC, datetime

import psycopg
import pytest

from app.adapters.db.generation_start_repo import PgGenerationStartRepo
from app.domain.credits.errors import DailyLimitReached, InsufficientCredits
from app.ports.credits import NewSession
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
