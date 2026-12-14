"""PgPaymentRepo: event dedupe on processed_at, and grant + intent + profile in one transaction."""

from contextlib import contextmanager

import pytest
from psycopg.types.json import Jsonb

from app.adapters.db.payment_repo import PgPaymentRepo
from tests.fakes.recording_pool import RecordingPool

INTENT = "22222222-2222-2222-2222-222222222222"
USER = "11111111-1111-1111-1111-111111111111"


class ScriptedPool(RecordingPool):
    """One row (or None) per statement, in order."""

    def __init__(self, *rows) -> None:
        super().__init__()
        self.script = list(rows)

    @contextmanager
    def connection(self, timeout=None):
        pool = self

        class _Conn(RecordingPool.connection_class):
            def execute(self, sql, params=None):
                row = pool.script.pop(0) if pool.script else None
                self._rows = [] if row is None else [row]
                return super().execute(sql, params)

        yield _Conn([], self.log)


def _record(*rows):
    pool = ScriptedPool(*rows)
    return PgPaymentRepo(pool).record_event("fake", "evt-1", {"a": 1}), pool


def test_a_new_event_is_inserted_with_its_payload():
    state, pool = _record({"id": 1})
    assert state == "new"
    [(sql, params)] = pool.log
    assert "on conflict (event_id) do nothing returning id" in sql
    assert isinstance(params["payload"], Jsonb) and params["payload"].obj == {"a": 1}


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        ({"provider": "fake", "processed_at": None}, "pending"),
        ({"provider": "fake", "processed_at": "2026-12-15"}, "processed"),
        ({"provider": "other", "processed_at": None}, "foreign"),
    ],
)
def test_an_existing_event_is_a_duplicate_only_once_processed(row, expected):
    assert _record(None, row)[0] == expected


def _fulfil(row, intent_id=INTENT):
    pool = ScriptedPool(row)  # the intent row answers the first statement
    return PgPaymentRepo(pool).fulfil(intent_id, "fake", "purchase:fake:evt-1"), pool


def test_fulfil_locks_the_intent_and_grants_its_stored_credits_in_one_transaction():
    result, pool = _fulfil({"user_id": USER, "credits": 50, "status": "created"})
    assert result == "granted"
    sqls = [sql for sql, _ in pool.log]
    assert (sqls[0], sqls[-1]) == ("begin", "commit")
    assert "for update" in sqls[1]
    assert "public.credits_grant" in sqls[2]
    assert pool.log[2][1] == {
        "user_id": USER,
        "amount": 50,
        "kind": "purchase",
        "idem": "purchase:fake:evt-1",
    }
    assert "set status = 'paid'" in sqls[3]
    assert "set never_paid = false" in sqls[4]
    assert len(sqls) == 6


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        (None, "unknown"),
        ({"user_id": None, "credits": 50, "status": "created"}, "unknown"),
        ({"user_id": USER, "credits": 50, "status": "paid"}, "not_payable"),
        ({"user_id": USER, "credits": 50, "status": "refunded"}, "not_payable"),
    ],
)
def test_fulfil_writes_nothing_unless_the_intent_is_payable(row, expected):
    result, pool = _fulfil(row)
    assert result == expected
    assert [sql for sql, _ in pool.log if "credits_grant" in sql or "update public" in sql] == []


@pytest.mark.parametrize("intent_id", [None, "", "not-a-uuid"])
def test_fulfil_with_a_malformed_intent_id_never_reaches_the_database(intent_id):
    result, pool = _fulfil(None, intent_id)
    assert result == "unknown"
    assert pool.log == []


def test_mark_processed():
    pool = ScriptedPool()
    PgPaymentRepo(pool).mark_processed("fake", "evt-1")
    [(sql, params)] = pool.log
    assert "set processed_at = now()" in sql
    assert params == {"provider": "fake", "event_id": "evt-1"}
