import socket

import psycopg
import pytest
from pydantic import SecretStr

from app.adapters.db.pool import FRESH_S, FreshnessCheck, db_health, make_pool
from app.config.db_settings import DbSettings
from app.config.settings import ConfigError
from tests.fakes.recording_pool import RecordingPool


def test_make_pool_is_lazy_and_configured():
    s = DbSettings(dsn=SecretStr("postgresql://u:pw@localhost:1/db"), pool_max=3)
    pool = make_pool(s)
    try:
        assert pool.closed  # open=False: no connection attempted
        assert pool.max_size == 3
        assert pool.kwargs["application_name"] == "cv-api"
        assert "pw" not in repr(pool.name)
    finally:
        pool.close()


def test_db_health_true_and_never_raises():
    pool = RecordingPool()
    assert db_health(pool) is True  # type: ignore[arg-type]
    pool.raise_on_connect = RuntimeError("boom password=x")
    assert db_health(pool) is False  # type: ignore[arg-type]


def test_pool_checks_connections_and_disables_prepared_statements():
    pool = make_pool(DbSettings(dsn=SecretStr("postgresql://u:pw@localhost:5432/db")))
    try:
        freshness = pool._check.__self__  # type: ignore[attr-defined]
        assert pool._check == freshness.check  # type: ignore[attr-defined]
        assert pool._reset == freshness.note_return  # type: ignore[attr-defined]
        assert pool.kwargs["prepare_threshold"] is None
    finally:
        pool.close()


@pytest.mark.parametrize(
    "dsn",
    [
        "postgresql://u:hunter2@aws-0-x.pooler.supabase.com:6543/postgres",
        "host=aws-0-x.pooler.supabase.com port=6543 user=u password=hunter2 dbname=postgres",
    ],
)
def test_transaction_pooler_port_is_rejected(dsn):
    with pytest.raises(ConfigError) as exc:
        make_pool(DbSettings(dsn=SecretStr(dsn)))
    assert "session pooler" in str(exc.value)
    assert "hunter2" not in str(exc.value) and "supabase.com" not in str(exc.value)


def test_unparsable_dsn_is_a_constant_config_error():
    with pytest.raises(ConfigError) as exc:
        make_pool(DbSettings(dsn=SecretStr("host=a password='hunter2")))
    assert "hunter2" not in str(exc.value)


class _Socketed:
    """An idle connection: a real socket pair, and the full check counted."""

    autocommit = True

    def __init__(self) -> None:
        self.ours, self.server = socket.socketpair()
        self.checks = 0

    def fileno(self) -> int:
        return self.ours.fileno()

    def execute(self, sql: str) -> None:
        assert sql == ""
        self.checks += 1

    def close(self) -> None:
        self.ours.close()
        self.server.close()


@pytest.fixture
def idle():
    conn = _Socketed()
    yield conn
    conn.close()


def _checks(conn, *, idle_s: float | None) -> int:
    clock = [100.0]
    freshness = FreshnessCheck(lambda: clock[0])
    if idle_s is not None:
        freshness.note_return(conn)
        clock[0] += idle_s
    freshness.check(conn)
    return conn.checks


def test_a_connection_used_moments_ago_is_not_asked_again(idle):
    assert _checks(idle, idle_s=FRESH_S - 1) == 0


@pytest.mark.parametrize("idle_s", [None, FRESH_S])
def test_a_new_or_idle_connection_gets_the_full_check(idle, idle_s):
    assert _checks(idle, idle_s=idle_s) == 1


def test_a_fresh_connection_the_server_closed_gets_the_full_check(idle):
    idle.server.close()
    assert _checks(idle, idle_s=1) == 1


def test_a_closed_connection_fails_the_check():
    class Dead(_Socketed):
        def execute(self, sql):
            raise psycopg.OperationalError("closed")

    conn = Dead()
    try:
        conn.server.close()
        with pytest.raises(psycopg.OperationalError):
            _checks(conn, idle_s=1)
    finally:
        conn.close()
