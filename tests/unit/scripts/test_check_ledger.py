from types import SimpleNamespace

import pytest
from structlog.testing import capture_logs

from app.adapters.db.errors import DbUnavailable
from app.ports.credits import Drift, StuckHold
from scripts import check_ledger as script


class _Audit:
    def __init__(self, drift=(), stuck=(), error: Exception | None = None) -> None:
        self.drift = list(drift)
        self.stuck = list(stuck)
        self.error = error

    def balance_drift(self) -> list[Drift]:
        if self.error:
            raise self.error
        return self.drift

    def stuck_holds(self, older_than_s: int = 300) -> list[StuckHold]:
        return self.stuck


class _Keys:
    def __init__(self, error: Exception | None = None) -> None:
        self.purged: list[int] = []
        self.error = error

    def purge_older_than(self, hours: int) -> int:
        if self.error:
            raise self.error
        self.purged.append(hours)
        return 4


def _container(audit: _Audit, keys: _Keys | None = None):
    closed: list = []
    c = SimpleNamespace(
        ledger_audit=audit, idempotency=keys or _Keys(), close=lambda: closed.append(True)
    )
    return c, closed


def _drift(n: int) -> list[Drift]:
    return [Drift(f"user-{i}", 10, 8, 0, 0) for i in range(n)]


def _stuck(n: int) -> list[StuckHold]:
    return [StuckHold(f"res-{i}", f"session-{i}", "failed") for i in range(n)]


@pytest.fixture
def sentry(monkeypatch) -> list[str]:
    sent: list[str] = []
    monkeypatch.setattr(script.sentry_sdk, "capture_message", lambda m, **kw: sent.append(m))
    monkeypatch.setattr(script.sentry_sdk, "capture_exception", lambda *a, **kw: None)
    return sent


def _run(argv, c):
    with capture_logs() as logs:
        code = script.main(argv, build=lambda: c)
    return code, logs


def test_clean_data_exits_zero_and_reports_nothing(sentry, capsys):
    c, closed = _container(_Audit())
    code, logs = _run([], c)
    assert code == 0
    assert sentry == []
    assert [e for e in logs if e["log_level"] == "error"] == []
    assert "0 drifting balances, 0 stuck holds" in capsys.readouterr().out
    assert c.idempotency.purged == []
    assert closed == [True]


@pytest.mark.parametrize(
    "audit, drift_count, stuck_count",
    [(_Audit(drift=_drift(1)), 1, 0), (_Audit(stuck=_stuck(1)), 0, 1)],
)
def test_a_violation_exits_one_logs_and_tells_sentry_once(sentry, audit, drift_count, stuck_count):
    c, closed = _container(audit)
    code, logs = _run([], c)
    assert code == 1
    assert sentry == ["credits.invariant_violation"]
    [event] = [e for e in logs if e["event"] == "credits.invariant_violation"]
    assert event["log_level"] == "error"
    assert (event["drift_count"], event["stuck_count"]) == (drift_count, stuck_count)
    assert event["user_ids"] == ["user-0"][:drift_count]
    assert event["reservation_ids"] == ["res-0"][:stuck_count]
    assert closed == [True]


def test_the_log_carries_full_counts_but_at_most_ten_ids(sentry):
    c, _ = _container(_Audit(drift=_drift(25), stuck=_stuck(12)))
    code, logs = _run([], c)
    assert code == 1
    assert sentry == ["credits.invariant_violation"]
    [event] = [e for e in logs if e["event"] == "credits.invariant_violation"]
    assert (event["drift_count"], event["stuck_count"]) == (25, 12)
    assert len(event["user_ids"]) == 10
    assert len(event["reservation_ids"]) == 10


def test_a_check_that_cannot_run_is_not_reported_as_success(sentry, capsys):
    c, closed = _container(_Audit(error=DbUnavailable()))
    code, logs = _run([], c)
    assert code == 2
    assert "drifting" not in capsys.readouterr().out
    [event] = [e for e in logs if e["event"] == "credits.invariant_check_failed"]
    assert event["error_type"] == "DbUnavailable"
    assert closed == [True]


def test_a_failed_build_exits_non_zero(sentry):
    def build():
        raise DbUnavailable

    with capture_logs():
        assert script.main([], build=build) == 2


def test_purge_without_yes_is_a_dry_run(sentry, capsys):
    c, _ = _container(_Audit())
    code, _logs = _run(["--purge-idempotency"], c)
    assert code == 0
    assert c.idempotency.purged == []
    assert "--yes" in capsys.readouterr().out


def test_yes_alone_deletes_nothing(sentry):
    c, _ = _container(_Audit())
    code, _logs = _run(["--yes"], c)
    assert code == 0
    assert c.idempotency.purged == []


def test_purge_with_yes_deletes_day_old_keys_even_after_a_violation(sentry, capsys):
    c, _ = _container(_Audit(stuck=_stuck(1)))
    code, _logs = _run(["--purge-idempotency", "--yes"], c)
    assert code == 1
    assert c.idempotency.purged == [24]
    assert "purged 4 idempotency keys" in capsys.readouterr().out


def test_a_failed_purge_exits_non_zero(sentry):
    c, closed = _container(_Audit(), _Keys(error=DbUnavailable()))
    code, _logs = _run(["--purge-idempotency", "--yes"], c)
    assert code == 2
    assert closed == [True]


def test_the_default_build_sets_up_logging_and_sentry(monkeypatch):
    calls: list = []
    c = SimpleNamespace(settings=SimpleNamespace(obs="obs"))
    monkeypatch.setattr("app.container.build_container", lambda: c)
    monkeypatch.setattr(
        "app.observability.logging.configure_logging", lambda obs: calls.append(("log", obs))
    )
    monkeypatch.setattr(
        "app.observability.sentry.init_sentry", lambda s: calls.append(("sentry", s))
    )
    assert script._build() is c
    assert calls == [("log", "obs"), ("sentry", c.settings)]
