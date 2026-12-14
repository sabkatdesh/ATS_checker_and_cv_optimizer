"""Payment webhook and checkout routes."""

import json

import pytest

from app.adapters.payments.null_provider import NullPaymentProvider
from app.adapters.payments.registry import provider_for
from app.config.credit_settings import PaymentsSettings
from app.config.settings import ConfigError
from app.ports.payments import PaymentIntent, PaymentsNotAvailable, WebhookRejected
from tests.fakes.backend import auth_header
from tests.fakes.fake_auth import USER_A
from tests.fakes.fake_payment_provider import sign

URL = "/payments/fake/webhook"


@pytest.fixture
def live(client):
    client.app.state.container.settings.payments = PaymentsSettings(buy_credits_live=True)
    return client


def _body(intent_id, event_id="evt-1", kind="payment_succeeded") -> bytes:
    return json.dumps({"event_id": event_id, "kind": kind, "intent_id": intent_id}).encode()


def _post(client, body, signature=None, url=URL):
    headers = {"X-Fake-Signature": sign(body) if signature is None else signature}
    return client.post(url, content=body, headers=headers)


def test_webhook_is_404_while_the_flag_is_off(client, backend):
    r = _post(client, _body(backend.payment_repo.add_intent(USER_A)))
    assert r.status_code == 404
    assert backend.payment_repo.events == {}


@pytest.mark.parametrize("provider", ["null", "bkash"])
def test_webhook_is_404_for_a_provider_that_is_not_active(live, backend, provider):
    assert _post(live, _body(None), url=f"/payments/{provider}/webhook").status_code == 404
    assert backend.payment_repo.events == {}


def test_bad_signature_is_400_and_stores_nothing(live, backend):
    r = _post(live, _body(backend.payment_repo.add_intent(USER_A)), signature="0" * 64)
    assert r.status_code == 400
    assert r.json()["code"] == "WEBHOOK_REJECTED"
    assert backend.payment_repo.events == {}
    assert backend.credits.ledger_rows == []


def test_a_valid_event_grants_once(live, backend):
    body = _body(backend.payment_repo.add_intent(USER_A, credits=50))
    first = _post(live, body)
    assert (first.status_code, first.json()) == (200, {"status": "processed"})
    replay = _post(live, body)
    assert (replay.status_code, replay.json()) == (200, {"status": "duplicate"})
    assert len(backend.credits.ledger_rows) == 1
    assert backend.credits.balance(USER_A) == (50, 0)


def test_payment_failed_is_stored_without_a_grant(live, backend):
    intent = backend.payment_repo.add_intent(USER_A)
    r = _post(live, _body(intent, kind="payment_failed"))
    assert (r.status_code, r.json()) == (200, {"status": "processed"})
    assert backend.payment_repo.events["evt-1"].payload["kind"] == "payment_failed"
    assert backend.credits.ledger_rows == []


def test_a_failed_grant_is_retried_on_redelivery(live, backend, monkeypatch):
    body = _body(backend.payment_repo.add_intent(USER_A))
    with monkeypatch.context() as patch:

        def boom(*_):
            raise RuntimeError("boom")

        patch.setattr(backend.credits, "grant", boom)
        assert _post(live, body).status_code == 500
    assert _post(live, body).json() == {"status": "processed"}
    assert backend.credits.balance(USER_A) == (50, 0)


def test_an_oversized_body_is_413(live, backend):
    big = b"x" * (64 * 1024 + 1)
    r = _post(live, big)
    assert r.status_code == 413
    assert r.json()["code"] == "PAYLOAD_TOO_LARGE"
    assert backend.payment_repo.events == {}


def test_an_oversized_streamed_body_without_a_length_is_413(live):
    chunks = (b"x" * 1024 for _ in range(65))
    assert live.post(URL, content=chunks).status_code == 413


def test_a_body_at_the_limit_is_read(live):
    body = _body(None).ljust(64 * 1024)
    assert _post(live, body).json() == {"status": "ignored"}


def test_checkout_requires_login(client):
    assert client.post("/billing/checkout").status_code == 401


@pytest.mark.parametrize("flag", [False, True])
def test_checkout_is_not_available(client, flag):
    client.app.state.container.settings.payments = PaymentsSettings(buy_credits_live=flag)
    r = client.post("/billing/checkout", headers=auth_header())
    assert r.status_code == 503
    assert r.json()["code"] == "PAYMENTS_NOT_AVAILABLE"


def test_the_null_provider_refuses_everything():
    provider = provider_for("null", PaymentsSettings())
    assert isinstance(provider, NullPaymentProvider) and provider.name == "null"
    intent = PaymentIntent("i", USER_A, "null", 100, "BDT", 1)
    with pytest.raises(PaymentsNotAvailable):
        provider.create_checkout(intent)
    with pytest.raises(PaymentsNotAvailable):
        provider.refund("ref")
    with pytest.raises(WebhookRejected):
        provider.verify_webhook({}, b"{}")


def test_an_unknown_provider_name_is_a_config_error():
    with pytest.raises(ConfigError):
        provider_for("bkash", PaymentsSettings())


@pytest.mark.parametrize("value", ["", "   "])
def test_an_empty_webhook_secret_counts_as_unset(value):
    assert PaymentsSettings(webhook_secret=value).webhook_secret is None
