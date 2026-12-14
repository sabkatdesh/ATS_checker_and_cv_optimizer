from datetime import UTC, datetime

import psycopg
import pytest

from app.adapters.db.credit_ops_repo import PgCreditOpsRepo
from app.domain.credits.errors import AlreadySettled, InsufficientCredits
from app.ports.credits import ReservationRow
from tests.fakes.recording_pool import RecordingPool, assert_user_scoped

UID = "11111111-1111-1111-1111-111111111111"
SID = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b"
RES = "22222222-2222-2222-2222-222222222222"


class _Raising(RecordingPool):
    def __init__(self, exc: Exception) -> None:
        super().__init__()
        self.raise_on_connect = exc


def test_reserve_calls_the_function_and_returns_the_reservation_id():
    pool = RecordingPool(rows=[{"id": RES}])
    assert PgCreditOpsRepo(pool).reserve(UID, SID, 8, "reserve:s") == RES
    ((sql, params),) = pool.log
    assert "public.credits_reserve(%(user_id)s, %(session_id)s, %(amount)s, %(idem)s)" in sql
    assert params == {"user_id": UID, "session_id": SID, "amount": 8, "idem": "reserve:s"}


def test_settle_calls_the_function():
    pool = RecordingPool()
    PgCreditOpsRepo(pool).settle(RES, 3, "settle:r")
    ((sql, params),) = pool.log
    assert "public.credits_settle(%(reservation_id)s, %(capture)s, %(idem)s)" in sql
    assert params == {"reservation_id": RES, "capture": 3, "idem": "settle:r"}


def test_tier_upgrade_calls_the_function_and_returns_the_balance():
    pool = RecordingPool(rows=[{"balance": 70}])
    repo = PgCreditOpsRepo(pool)
    assert repo.tier_upgrade(UID, SID, "standard", "premium", 4, "upgrade:s:premium") == 70
    ((sql, params),) = pool.log
    assert "public.credits_tier_upgrade(" in sql
    assert params == {
        "user_id": UID,
        "session_id": SID,
        "from_tier": "standard",
        "to_tier": "premium",
        "amount": 4,
        "idem": "upgrade:s:premium",
    }


def test_reserve_and_upgrade_report_the_required_amount():
    repo = PgCreditOpsRepo(_Raising(psycopg.errors.RaiseException("INSUFFICIENT_CREDITS")))
    with pytest.raises(InsufficientCredits) as ei:
        repo.reserve(UID, SID, 8, "k")
    assert ei.value.required == 8
    with pytest.raises(InsufficientCredits) as ei:
        repo.tier_upgrade(UID, SID, "standard", "premium", 4, "k")
    assert ei.value.required == 4


def test_settle_key_collision_is_already_settled():
    repo = PgCreditOpsRepo(_Raising(psycopg.errors.UniqueViolation("dup")))
    with pytest.raises(AlreadySettled):
        repo.settle(RES, 0, "k")


def test_open_reservation_is_the_newest_of_any_status_for_the_user():
    pool = RecordingPool(rows=[{"id": RES, "amount": 8, "captured": 8, "status": "captured"}])
    row = PgCreditOpsRepo(pool).open_reservation(UID, SID)
    assert row == ReservationRow(RES, 8, 8, "captured")
    ((sql, params),) = pool.log
    assert_user_scoped(sql)
    assert "session_id = %(session_id)s" in sql
    assert "order by created_at desc, id desc limit 1" in sql
    assert "status =" not in sql
    assert params == {"user_id": UID, "session_id": SID}


def test_open_reservation_missing_or_malformed_id_is_none():
    assert PgCreditOpsRepo(RecordingPool()).open_reservation(UID, SID) is None
    pool = RecordingPool()
    assert PgCreditOpsRepo(pool).open_reservation(UID, "not-a-uuid") is None
    assert pool.log == []


def test_ledger_page_first_page_has_no_cursor_filter():
    pool = RecordingPool(rows=[{"id": 1}])
    assert PgCreditOpsRepo(pool).ledger_page(UID, None, 20) == [{"id": 1}]
    ((sql, params),) = pool.log
    assert_user_scoped(sql)
    assert "order by created_at desc, id desc limit %(limit)s" in sql
    assert "(created_at, id) <" not in sql
    assert params == {"user_id": UID, "limit": 20}


def test_ledger_page_after_a_cursor_filters_on_created_at_and_id():
    pool = RecordingPool()
    at = datetime(2026, 1, 2, tzinfo=UTC)
    PgCreditOpsRepo(pool).ledger_page(UID, (at, 7), 5)
    ((sql, params),) = pool.log
    assert_user_scoped(sql)
    assert "(created_at, id) < (%(before_at)s, %(before_id)s)" in sql
    assert params == {"user_id": UID, "limit": 5, "before_at": at, "before_id": 7}
