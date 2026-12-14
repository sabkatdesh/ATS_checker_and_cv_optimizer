from zoneinfo import ZoneInfo

import pytest
import yaml

from app.config.settings import AppSettings, ConfigError, load_settings


def test_defaults():
    s = AppSettings(_env_file=None)
    assert s.limits.never_paid_daily_generations == 5
    assert s.limits.day_timezone == "Asia/Dhaka"
    assert ZoneInfo(s.limits.day_timezone).key == "Asia/Dhaka"
    assert s.payments.buy_credits_live is False
    assert s.payments.provider == "null"
    assert s.payments.webhook_secret is None


def test_env_override(monkeypatch):
    monkeypatch.setenv("LIMITS__NEVER_PAID_DAILY_GENERATIONS", "3")
    monkeypatch.setenv("PAYMENTS__BUY_CREDITS_LIVE", "true")
    s = AppSettings(_env_file=None)
    assert s.limits.never_paid_daily_generations == 3
    assert s.payments.buy_credits_live is True


@pytest.mark.parametrize("name", ["Mars/Olympus", "", "../UTC", "Asia"])
def test_invalid_timezone_rejected(name):
    with pytest.raises(ConfigError, match="limits.day_timezone"):
        load_settings(_env_file=None, limits={"day_timezone": name})


def test_webhook_secret_never_in_repr():
    s = AppSettings(_env_file=None, payments={"webhook_secret": "hunter2"})
    assert "hunter2" not in repr(s)


def test_default_pricing_file():
    path = AppSettings(_env_file=None).pricing.file
    assert path.name == "pricing.yaml"
    table = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert list(table["tiers"].items()) == [("standard", 8), ("designed", 10), ("premium", 12)]
    assert table == {
        "version": 1,
        "tiers": {"standard": 8, "designed": 10, "premium": 12},
        "options": {"cover_letter": 5, "deep_tailoring": 3},
        "max_price": 20,
        "profile_import": {"price": 2, "first_free": True},
        "refunds": {"analysis_fee": 2, "after_rewrite_refund_ratio": 0.5},
    }
