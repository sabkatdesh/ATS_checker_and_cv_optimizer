import pytest

from app.adapters.db.credit_ops_repo import PgCreditOpsRepo
from app.adapters.db.credit_repo import PgCreditRepo
from app.adapters.db.idempotency_repo import PgIdempotencyStore
from app.adapters.db.payment_repo import PgPaymentRepo
from app.adapters.payments.null_provider import NullPaymentProvider
from app.config.settings import AppSettings, ConfigError
from app.container import Container
from tests.fakes.backend import FakeBackend
from tests.fakes.recording_pool import RecordingPool


def _settings(**kwargs) -> AppSettings:
    return AppSettings(_env_file=None, **kwargs)


def test_default_credit_repos_share_the_pool_and_are_cached():
    container = Container(_settings(), pool=RecordingPool())
    assert isinstance(container.credit_ops, PgCreditOpsRepo)
    assert isinstance(container.credits, PgCreditRepo)
    assert container.credit_ops is container.credit_ops


def test_credit_overrides_win_and_the_fakes_share_one_ledger():
    backend = FakeBackend()
    container = Container(_settings(), **backend.repos())
    assert container.credit_ops is backend.credit_ops
    container.credits.grant("u", 10, "adjustment", "g")
    container.credit_ops.reserve("u", "s", 4, "r")
    assert container.credits.balance("u") == (10, 4)


def test_price_list_is_loaded_once():
    container = Container(_settings())
    assert container.pricing is container.validate_pricing_config()
    assert container.pricing.tiers["standard"] == 8


def test_bad_price_list_is_a_config_error(tmp_path):
    container = Container(_settings(pricing={"file": tmp_path / "missing.yaml"}))
    with pytest.raises(ConfigError):
        container.validate_pricing_config()


def test_idempotency_store_defaults_to_postgres_and_can_be_overridden():
    container = Container(_settings(), pool=RecordingPool())
    assert isinstance(container.idempotency, PgIdempotencyStore)
    assert container.idempotency is container.idempotency
    backend = FakeBackend()
    assert Container(_settings(), **backend.repos()).idempotency is backend.idempotency


def test_payments_default_to_the_null_provider_and_postgres_records():
    container = Container(_settings(), pool=RecordingPool())
    assert isinstance(container.payment_provider, NullPaymentProvider)
    assert isinstance(container.payment_repo, PgPaymentRepo)
    assert container.payment_repo is container.payment_repo
    backend = FakeBackend()
    fakes = Container(_settings(), **backend.repos())
    assert fakes.payment_provider is backend.payment_provider
    assert fakes.payment_repo is backend.payment_repo


def test_unknown_payment_provider_fails_at_construction():
    with pytest.raises(ConfigError):
        Container(_settings(payments={"provider": "bkash"}))
