"""PgIdempotencyStore: statements are user scoped and the stored row decides the result."""

from contextlib import contextmanager

import psycopg
import pytest

from app.adapters.db.errors import DbUnavailable
from app.adapters.db.idempotency_repo import PgIdempotencyStore
from app.ports.idempotency import InProgress, Mismatch, New, Replay
from tests.fakes.recording_pool import RecordingConnection, RecordingPool, assert_user_scoped


class ScriptedPool(RecordingConnection):
    """One row (or None) per statement, in order."""

    def __init__(self, *rows) -> None:
        self.rows = list(rows)
        self.log: list[tuple[str, dict]] = []

    @contextmanager
    def connection(self):
        yield self

    def execute(self, sql, params=None):
        self.log.append((sql, params))
        self._row = self.rows.pop(0)
        return self

    def fetchone(self):
        return self._row


def _stored(status_code=None, response=None, route="R", request_hash="h"):
    return {
        "route": route,
        "request_hash": request_hash,
        "status_code": status_code,
        "response": response,
    }


def _begin(*rows):
    pool = ScriptedPool(*rows)
    result = PgIdempotencyStore(pool).begin("u", "k", "R", "h")
    for sql, params in pool.log:
        assert_user_scoped(sql)
        assert params["user_id"] == "u"
    return result, pool


def test_begin_inserts_the_in_progress_row():
    result, pool = _begin({"key": "k"})
    assert result == New()
    assert len(pool.log) == 1
    assert "on conflict (user_id, key) do nothing" in pool.log[0][0]


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        (_stored(), InProgress()),
        (_stored(202, {"a": 1}), Replay(202, {"a": 1})),
        (_stored(202, {}, request_hash="other"), Mismatch()),
        (_stored(route="other"), Mismatch()),
    ],
)
def test_begin_on_an_existing_key(row, expected):
    assert _begin(None, row)[0] == expected


def test_a_key_released_between_the_two_statements_is_reported_in_progress():
    assert _begin(None, None)[0] == InProgress()


def test_complete_release_and_purge():
    pool = RecordingPool(rowcount=3)
    store = PgIdempotencyStore(pool)
    store.complete("u", "k", 200, {"a": 1})
    store.release("u", "k")
    for sql, _ in pool.log:
        assert_user_scoped(sql)
    assert pool.log[0][1]["response"].obj == {"a": 1}
    assert store.purge_older_than(24) == 3
    assert pool.log[2][1] == {"hours": 24}


def test_driver_errors_are_mapped():
    pool = RecordingPool()
    pool.raise_on_connect = psycopg.OperationalError("dsn secret")
    with pytest.raises(DbUnavailable):
        PgIdempotencyStore(pool).begin("u", "k", "R", "h")
