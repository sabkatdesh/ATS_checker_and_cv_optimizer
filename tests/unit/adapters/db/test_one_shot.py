"""autocommit(): on inside the block only, and never touched on a connection it cannot reset."""

import pytest
from psycopg.pq import TransactionStatus

from app.adapters.db.one_shot import autocommit
from tests.fakes.recording_pool import RecordingConnection, RecordingPool


def _pool_of(conn: RecordingConnection) -> RecordingPool:
    pool = RecordingPool()
    pool.connection_class = lambda *args: conn  # type: ignore[assignment]
    return pool


def _connection() -> RecordingConnection:
    return RecordingConnection([], [])


def test_the_mode_is_on_only_inside():
    conn = _connection()
    with autocommit(_pool_of(conn)) as given:
        assert given is conn and conn.autocommit is True
    assert conn.autocommit is False


def test_the_mode_is_reset_after_a_rejected_statement():
    conn = _connection()
    with pytest.raises(ValueError), autocommit(_pool_of(conn)):
        raise ValueError
    assert conn.autocommit is False


@pytest.mark.parametrize("state", ["closed", "active"])
def test_a_broken_connection_is_left_to_the_pool(state):
    class Broken(RecordingConnection):
        def __setattr__(self, name, value):
            assert (name, value) != ("autocommit", False), "psycopg would refuse this"
            super().__setattr__(name, value)

    conn = Broken([], [])
    if state == "closed":
        conn.closed = True
    else:
        conn.info = type("Info", (), {"transaction_status": TransactionStatus.ACTIVE})()
    with pytest.raises(OSError), autocommit(_pool_of(conn)):
        raise OSError
