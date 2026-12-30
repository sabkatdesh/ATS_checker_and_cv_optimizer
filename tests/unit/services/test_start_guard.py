from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.adapters.db.ops_repo import MemoryOpsRepo
from app.config.ops_settings import OpsSettings
from app.services import start_guard
from app.services.start_guard import StartGuard
from tests.fakes.frozen_clock import FrozenClock

# 16:00 UTC is 22:00 in Dhaka (UTC+6): midnight there is two hours away.
NOW = datetime(2026, 12, 31, 16, 0, tzinfo=UTC)


def make(repo: MemoryOpsRepo, clock: FrozenClock | None = None, **ops: object) -> StartGuard:
    return StartGuard(repo, OpsSettings(**ops), clock or FrozenClock(NOW), "Asia/Dhaka")


@pytest.fixture
def alerts(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []
    monkeypatch.setattr(start_guard, "alert", lambda name, **_: seen.append(name))
    monkeypatch.setattr(start_guard, "alert_warning", lambda name, **_: seen.append(name))
    return seen


@pytest.mark.parametrize(("spent", "allowed"), [("2.99", True), ("3.00", False)])
def test_the_daily_limit(spent: str, allowed: bool, alerts: list[str]) -> None:
    repo = MemoryOpsRepo()
    repo.add_spend(NOW, Decimal(spent))
    verdict = make(repo).check()
    assert verdict.allowed is allowed
    if not allowed:
        assert (verdict.reason, verdict.retry_after_s) == ("daily_spend", 2 * 3600)


def test_the_day_ends_at_dhaka_midnight(alerts: list[str]) -> None:
    repo = MemoryOpsRepo()
    repo.add_spend(NOW - timedelta(hours=23), Decimal(5))  # 23:00 yesterday in Dhaka
    assert make(repo).check().allowed


def test_the_monthly_limit(alerts: list[str]) -> None:
    repo = MemoryOpsRepo()
    repo.add_spend(NOW - timedelta(days=5), Decimal(30))
    verdict = make(repo).check()
    assert (verdict.allowed, verdict.reason) == (False, "monthly_spend")
    assert make(repo, monthly_llm_usd=None).check().allowed


def test_the_owner_switch_acts_once_the_cache_is_old(alerts: list[str]) -> None:
    repo, clock = MemoryOpsRepo(), FrozenClock(NOW)
    guard = make(repo, clock)
    assert guard.check().allowed
    repo.set_flag("generation", False, {})
    assert guard.check().allowed  # cached
    clock.advance(16)
    assert guard.check().reason == "switched_off"


def test_a_denied_model_pauses_starts_for_ten_minutes(alerts: list[str]) -> None:
    repo, clock = MemoryOpsRepo(), FrozenClock(NOW)
    guard = make(repo, clock)
    guard.note_auth_denied()
    assert alerts == ["llm.auth_denied"]
    verdict = guard.check()
    assert (verdict.reason, verdict.retry_after_s) == ("llm_blocked", 600)
    clock.advance(601)
    assert guard.check().allowed


def test_each_spend_alert_fires_once_per_period(alerts: list[str]) -> None:
    repo, clock = MemoryOpsRepo(), FrozenClock(NOW)
    repo.add_spend(NOW - timedelta(days=5), Decimal(16))
    for _ in range(2):
        make(repo, clock).check()  # a second process sees the same record
    assert alerts == ["spend.month_50"]
    repo.add_spend(NOW, Decimal(9))
    make(repo, clock).check()
    assert alerts == ["spend.month_50", "spend.month_80", "spend.day_100"]


def test_an_unreadable_store_does_not_block(alerts: list[str]) -> None:
    class Broken(MemoryOpsRepo):
        def snapshot(self, *_a: object) -> None:  # type: ignore[override]
            raise RuntimeError("down")

    assert make(Broken()).check().allowed
