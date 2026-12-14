import psycopg
import pytest

from app.adapters.db.errors import DbUnavailable
from app.adapters.db.ledger_audit_repo import PgLedgerAuditRepo
from app.domain.sessions.status import TERMINAL_STATUSES
from app.ports.credits import Drift, StuckHold
from tests.fakes.recording_pool import RecordingPool


def _sql(pool: RecordingPool) -> str:
    [(sql, _)] = pool.log
    return " ".join(sql.split())


def test_balance_drift_maps_rows():
    row = {"user_id": "u1", "balance": 10, "ledger_balance": 8, "held": 3, "ledger_held": 0}
    assert PgLedgerAuditRepo(RecordingPool([row])).balance_drift() == [Drift("u1", 10, 8, 3, 0)]


def test_balance_drift_compares_all_three_sources_from_both_sides():
    pool = RecordingPool()
    assert PgLedgerAuditRepo(pool).balance_drift() == []
    sql = _sql(pool)
    # a user missing from either side must still come out of the join
    assert sql.count("full join") == 2
    assert "b.user_id is null" in sql
    # anonymised ledger rows are not drift
    assert "where user_id is not null" in sql
    assert "sum(delta_balance)" in sql and "sum(delta_held)" in sql
    assert "sum(amount - captured)" in sql and "where status = 'held'" in sql


def test_stuck_holds_maps_rows_and_binds_the_status_rules():
    row = {"reservation_id": "r1", "session_id": None, "status": None}
    pool = RecordingPool([row])
    assert PgLedgerAuditRepo(pool).stuck_holds() == [StuckHold("r1", None, None)]
    [(_, params)] = pool.log
    assert params["older_than_s"] == 300
    assert params["active_older_than_s"] == 3600
    assert set(params["terminal"]) == TERMINAL_STATUSES
    assert set(params["active"]) == {"draft", "queued", "running"}  # never awaiting_input
    sql = _sql(pool)
    assert "r.status = 'held'" in sql
    assert "left join public.cv_sessions" in sql


def test_stuck_holds_age_is_configurable():
    pool = RecordingPool()
    PgLedgerAuditRepo(pool).stuck_holds(older_than_s=60)
    assert pool.log[0][1]["older_than_s"] == 60


@pytest.mark.parametrize("method", ["balance_drift", "stuck_holds"])
def test_database_errors_are_mapped(method):
    pool = RecordingPool()
    pool.raise_on_connect = psycopg.OperationalError("boom")
    with pytest.raises(DbUnavailable):
        getattr(PgLedgerAuditRepo(pool), method)()


def test_container_builds_the_repo_once():
    from app.config.settings import AppSettings
    from app.container import Container

    c = Container(AppSettings(_env_file=None), pool=RecordingPool())  # type: ignore[arg-type]
    assert isinstance(c.ledger_audit, PgLedgerAuditRepo)
    assert c.ledger_audit is c.ledger_audit
