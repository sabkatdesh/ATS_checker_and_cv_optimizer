"""handle_webhook: verify, dedupe, grant from the stored intent, mark processed."""

import json
import uuid

import pytest
from structlog.testing import capture_logs

from app.ports.payments import WebhookRejected
from app.services.payment_webhook import WebhookDeps, handle_webhook
from tests.fakes.fake_payment_provider import SECRET, FakePaymentProvider, sign
from tests.fakes.memory_payments import MemoryPaymentRepo
from tests.fakes.memory_repos import MemoryCreditRepo, MemoryProfileRepo

USER = "11111111-1111-1111-1111-111111111111"


@pytest.fixture
def credits():
    return MemoryCreditRepo()


@pytest.fixture
def profiles():
    return MemoryProfileRepo()


@pytest.fixture
def repo(credits, profiles):
    return MemoryPaymentRepo(credits, profiles)


@pytest.fixture
def deliver(repo):
    def _deliver(intent_id, event_id="evt-1", kind="payment_succeeded", signature=None, **extra):
        data = {"event_id": event_id, "kind": kind, "intent_id": intent_id, **extra}
        body = json.dumps(data).encode()
        headers = {"X-Fake-Signature": signature if signature is not None else sign(body)}
        return handle_webhook("fake", headers, body, WebhookDeps(FakePaymentProvider(), repo))

    return _deliver


def test_success_grants_the_stored_credits_and_ignores_the_payload_amount(
    deliver, repo, credits, profiles
):
    intent = repo.add_intent(USER, credits=50)
    assert deliver(intent, credits=999_999) == "processed"
    assert credits.balance(USER) == (50, 0)
    [row] = credits.ledger_rows
    assert (row["kind"], row["delta_balance"]) == ("purchase", 50)
    assert "purchase:fake:evt-1" in credits.by_key
    assert repo.intents[intent].status == "paid"
    assert profiles.never_paid(USER) is False
    assert repo.events["evt-1"].processed


def test_replay_is_a_duplicate_with_no_second_ledger_row(deliver, repo, credits):
    intent = repo.add_intent(USER)
    deliver(intent)
    assert deliver(intent) == "duplicate"
    assert len(credits.ledger_rows) == 1


def test_a_recorded_but_unprocessed_event_is_reprocessed(deliver, repo, credits, monkeypatch):
    intent = repo.add_intent(USER)
    grant = credits.grant

    def fail_once(*args):
        monkeypatch.setattr(credits, "grant", grant)
        raise RuntimeError("database went away")

    monkeypatch.setattr(credits, "grant", fail_once)
    with pytest.raises(RuntimeError):
        deliver(intent)
    assert not repo.events["evt-1"].processed
    assert credits.ledger_rows == []

    assert deliver(intent) == "processed"
    assert credits.balance(USER) == (50, 0)
    assert deliver(intent) == "duplicate"


def test_a_second_event_for_a_paid_intent_does_not_grant_again(deliver, repo, credits):
    intent = repo.add_intent(USER)
    deliver(intent, event_id="evt-1")
    assert deliver(intent, event_id="evt-2") == "ignored"
    assert credits.balance(USER) == (50, 0)
    assert repo.events["evt-2"].processed


@pytest.mark.parametrize("intent_id", [None, "not-a-uuid", str(uuid.uuid4())])
def test_unknown_intent_is_recorded_but_not_granted(deliver, repo, credits, intent_id):
    assert deliver(intent_id) == "ignored"
    assert "evt-1" in repo.events
    assert credits.ledger_rows == []


@pytest.mark.parametrize("over", [{"provider": "other"}, {"user_id": None}])
def test_an_intent_of_another_provider_or_a_deleted_account_is_not_granted(
    deliver, repo, credits, over
):
    intent = repo.add_intent(**{"user_id": USER, **over})
    assert deliver(intent) == "ignored"
    assert credits.ledger_rows == []


@pytest.mark.parametrize(
    ("kind", "result"), [("payment_failed", "processed"), ("refunded", "ignored")]
)
def test_other_kinds_are_stored_without_credit_changes(deliver, repo, credits, kind, result):
    intent = repo.add_intent(USER)
    assert deliver(intent, kind=kind) == result
    assert repo.events["evt-1"].processed
    assert repo.intents[intent].status == "created"
    assert credits.ledger_rows == []


def test_an_event_id_already_used_by_another_provider_is_ignored(deliver, repo, credits):
    repo.record_event("other", "evt-1", {})
    with capture_logs() as logs:
        assert deliver(repo.add_intent(USER)) == "ignored"
    assert credits.ledger_rows == []
    assert [e["event"] for e in logs] == ["payments.event_id_collision"]


@pytest.mark.parametrize("signature", ["", "0" * 64, "é"])
def test_a_bad_signature_stores_nothing(deliver, repo, credits, signature):
    with pytest.raises(WebhookRejected):
        deliver(repo.add_intent(USER), signature=signature)
    assert repo.events == {}
    assert credits.ledger_rows == []


def test_logs_carry_no_payload_signature_or_secret(deliver, repo):
    with capture_logs() as logs:
        deliver(None, note="private-payload-marker")
        deliver(repo.add_intent(USER), event_id="evt-2", kind="refunded")
    text = json.dumps(logs, default=str)
    assert logs
    assert "private-payload-marker" not in text
    assert SECRET not in text
    assert sign(b"") not in text and "payload" not in text
