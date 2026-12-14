"""PgTierUpgradeRepo: one transaction, session lock then re-read then charge then raise."""

import psycopg
import pytest

from app.adapters.db.tier_upgrade_repo import PgTierUpgradeRepo
from app.domain.credits.errors import CreditsRejected, InsufficientCredits
from app.ports.credits import TierUpgrade
from tests.fakes.recording_pool import RecordingConnection, RecordingPool, assert_user_scoped

UID = "11111111-1111-1111-1111-111111111111"
SID = "22222222-2222-2222-2222-222222222222"
KEY = f"upgrade:{SID}:premium"


def _steps(pool):
    markers = (
        ("pg_advisory_xact_lock", "lock"),
        ("select paid_tier", "read"),
        ("credits_tier_upgrade", "charge"),
        ("update public.cv_sessions", "raise"),
    )
    return [next((n for m, n in markers if m in sql), sql) for sql, _ in pool.log]


def _upgrade(pool, charge_for):
    return PgTierUpgradeRepo(pool).upgrade(UID, SID, "premium", charge_for, KEY)


def test_a_charge_reads_charges_and_raises_in_one_transaction():
    pool = RecordingPool(rows=[{"paid_tier": "designed", "balance": 90}])
    seen: list[str | None] = []

    def charge_for(paid):
        seen.append(paid)
        return 2

    assert _upgrade(pool, charge_for) == TierUpgrade("premium", 2)
    assert seen == ["designed"]  # the tier read under the lock
    assert _steps(pool) == ["begin", "lock", "read", "charge", "raise", "commit"]
    lock, read, charge, raised = (p for _, p in pool.log[1:-1])
    assert lock == {"session_id": SID}
    assert read == {"user_id": UID, "session_id": SID}
    assert charge == {
        "user_id": UID,
        "session_id": SID,
        "from_tier": "designed",
        "to_tier": "premium",
        "amount": 2,
        "idem": KEY,
    }
    assert raised == {"user_id": UID, "session_id": SID, "to_tier": "premium"}
    for sql, _ in (pool.log[2], pool.log[4]):
        assert_user_scoped(sql)


def test_a_session_with_no_recorded_tier_is_charged_from_standard():
    pool = RecordingPool(rows=[{"paid_tier": None, "balance": 90}])
    _upgrade(pool, lambda paid: 4)
    assert pool.log[3][1]["from_tier"] == "standard"


def test_nothing_to_charge_leaves_the_tier():
    pool = RecordingPool(rows=[{"paid_tier": "premium"}])
    assert _upgrade(pool, lambda paid: 0) == TierUpgrade("premium", 0)
    assert _steps(pool) == ["begin", "lock", "read", "commit"]


def test_a_missing_session_is_never_charged():
    pool = RecordingPool()
    with pytest.raises(CreditsRejected):
        _upgrade(pool, lambda paid: 4)
    assert _steps(pool) == ["begin", "lock", "read", "rollback"]


def test_insufficient_credits_rolls_back_and_reports_the_amount():
    class Refusing(RecordingConnection):
        def execute(self, sql, params=None):
            if "credits_tier_upgrade" in sql:
                raise psycopg.errors.RaiseException("INSUFFICIENT_CREDITS")
            return super().execute(sql, params)

    class RefusingPool(RecordingPool):
        connection_class = Refusing

    pool = RefusingPool(rows=[{"paid_tier": "standard"}])
    with pytest.raises(InsufficientCredits) as e:
        _upgrade(pool, lambda paid: 4)
    assert e.value.required == 4
    assert _steps(pool) == ["begin", "lock", "read", "rollback"]
