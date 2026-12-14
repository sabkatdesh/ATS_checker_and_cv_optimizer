"""The payment socket on real Postgres: one grant per intent, whatever is redelivered."""

import json
from collections.abc import Iterator

import pytest

from app.adapters.db import payment_repo
from app.adapters.db.errors import DbInvalidData
from app.adapters.db.payment_repo import PgPaymentRepo
from app.adapters.db.profile_repo import PgProfileRepo
from app.domain.common import uuid7
from app.domain.credits.errors import CreditsRejected
from app.services.payment_webhook import WebhookDeps, handle_webhook
from tests.fakes.fake_payment_provider import SIGNATURE_HEADER, FakePaymentProvider, sign
from tests.remote._credit_helpers import ledger_rows, run_together, wide_pool
from tests.remote._helpers import Conn, assert_invariant, grant, new_key, one, scalar

PROVIDER = "fake"


class Records:
    """Intents and event ids this test made; neither goes away with the Auth user."""

    def __init__(self, conn: Conn) -> None:
        self.conn = conn
        self.intents: list[str] = []
        self.events: list[str] = []

    def intent(self, uid: str, credits: int = 50, provider: str = PROVIDER) -> str:
        sql = (
            "insert into public.payment_intents (user_id, provider, amount_minor, credits) "
            "values (%s, %s, 100, %s) returning id::text"
        )
        self.intents.append(str(scalar(self.conn, sql, (uid, provider, credits))))
        return self.intents[-1]

    def event_id(self) -> str:
        self.events.append(f"m5test-{uuid7()}")
        return self.events[-1]


@pytest.fixture
def records(backend_conn: Conn) -> Iterator[Records]:
    made = Records(backend_conn)
    try:
        yield made
    finally:
        backend_conn.execute(
            "delete from public.payment_events where event_id = any(%s)", (made.events,)
        )
        backend_conn.execute(
            "delete from public.payment_intents where id = any(%s::uuid[])", (made.intents,)
        )


def _deliver(pool, event_id: str, intent_id: str, kind: str = "payment_succeeded") -> str:
    body = json.dumps({"event_id": event_id, "kind": kind, "intent_id": intent_id}).encode()
    deps = WebhookDeps(FakePaymentProvider(), PgPaymentRepo(pool))
    return handle_webhook(PROVIDER, {SIGNATURE_HEADER: sign(body)}, body, deps)


def _purchases(conn: Conn, uid: str) -> list[tuple[int, str]]:
    return [
        (r["delta_balance"], r["idempotency_key"])
        for r in ledger_rows(conn, uid)
        if r["kind"] == "purchase"
    ]


def _status(conn: Conn, intent_id: str) -> str:
    return str(
        scalar(conn, "select status from public.payment_intents where id = %s", (intent_id,))
    )


def test_payment_grants_once(user_a, records: Records, backend_conn: Conn, backend_pool) -> None:
    uid, intent = user_a.id, records.intent(user_a.id)
    profiles, event = PgProfileRepo(backend_pool), records.event_id()
    assert profiles.never_paid(uid) is True

    assert _deliver(backend_pool, event, intent) == "processed"
    assert _purchases(backend_conn, uid) == [(50, f"purchase:{PROVIDER}:{event}")]
    assert _status(backend_conn, intent) == "paid"
    assert profiles.never_paid(uid) is False
    stored = one(
        backend_conn,
        "select provider, processed_at, payload from public.payment_events where event_id = %s",
        (event,),
    )
    assert stored["provider"] == PROVIDER and stored["processed_at"] is not None
    assert stored["payload"]["intent_id"] == intent

    assert _deliver(backend_pool, event, intent) == "duplicate"  # redelivery
    assert _deliver(backend_pool, records.event_id(), intent) == "ignored"  # second event id
    assert len(_purchases(backend_conn, uid)) == 1
    assert assert_invariant(backend_conn, uid) == (50, 0)


def _assert_unpaid(conn: Conn, pool, uid: str, intent: str, balance_held: tuple[int, int]) -> None:
    assert _status(conn, intent) == "created"
    assert PgProfileRepo(pool).never_paid(uid) is True
    assert _purchases(conn, uid) == []
    assert assert_invariant(conn, uid) == balance_held


def test_fulfil_with_a_used_key_leaves_the_intent_unpaid(
    user_a, records: Records, backend_conn: Conn, backend_pool
) -> None:
    uid, intent = user_a.id, records.intent(user_a.id)
    key = new_key("m5-used-purchase-key")
    grant(backend_conn, uid, 5, key, kind="adjustment")

    with pytest.raises(CreditsRejected) as exc:
        PgPaymentRepo(backend_pool).fulfil(intent, PROVIDER, key)

    assert exc.value.code == "IDEMPOTENCY_MISMATCH"
    _assert_unpaid(backend_conn, backend_pool, uid, intent, (5, 0))


def test_fulfil_failing_after_the_grant_rolls_it_back(
    user_a,
    records: Records,
    backend_conn: Conn,
    backend_pool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid, intent = user_a.id, records.intent(user_a.id)
    # The last statement of the transaction fails, after the grant and the intent update.
    broken = "select 1 / 0 from public.profiles where user_id = %(user_id)s"
    monkeypatch.setattr(payment_repo, "_HAS_PAID", broken)

    with pytest.raises(DbInvalidData):
        PgPaymentRepo(backend_pool).fulfil(intent, PROVIDER, new_key("m5-rollback"))

    _assert_unpaid(backend_conn, backend_pool, uid, intent, (0, 0))


def test_redelivery_after_a_lost_mark_does_not_grant_again(
    user_a, records: Records, backend_conn: Conn, backend_pool
) -> None:
    uid, intent = user_a.id, records.intent(user_a.id)
    repo, event = PgPaymentRepo(backend_pool), records.event_id()
    # The process died after the grant committed and before the event was marked.
    assert repo.record_event(PROVIDER, event, {}) == "new"
    assert repo.fulfil(intent, PROVIDER, f"purchase:{PROVIDER}:{event}") == "granted"
    assert repo.record_event(PROVIDER, event, {}) == "pending"

    assert _deliver(backend_pool, event, intent) == "ignored"
    assert repo.record_event(PROVIDER, event, {}) == "processed"
    assert assert_invariant(backend_conn, uid) == (50, 0)


def test_unpayable_and_foreign_events_grant_nothing(
    user_a, records: Records, backend_conn: Conn, backend_pool
) -> None:
    uid, repo = user_a.id, PgPaymentRepo(backend_pool)
    other = records.intent(uid, provider="m5test-other")
    for intent_id in (str(uuid7()), "not-a-uuid", other):
        assert repo.fulfil(intent_id, PROVIDER, f"purchase:m5test:{uuid7()}") == "unknown"
    taken = records.event_id()
    assert repo.record_event("m5test-other", taken, {}) == "new"
    assert repo.record_event(PROVIDER, taken, {}) == "foreign"
    assert _deliver(backend_pool, taken, records.intent(uid)) == "ignored"
    failed = records.intent(uid)
    assert _deliver(backend_pool, records.event_id(), failed, "payment_failed") == "processed"
    assert _status(backend_conn, failed) == "created"
    assert _purchases(backend_conn, uid) == []
    assert PgProfileRepo(backend_pool).never_paid(uid) is True


def test_concurrent_events_for_one_intent_grant_once(
    user_a, records: Records, backend_conn: Conn, remote_env
) -> None:
    uid, intent = user_a.id, records.intent(user_a.id)
    events = [records.event_id() for _ in range(4)]
    with wide_pool(remote_env) as pool:
        results = run_together(4, lambda i: _deliver(pool, events[i], intent))
    assert sorted(map(str, results)) == ["ignored"] * 3 + ["processed"], results
    assert len(_purchases(backend_conn, uid)) == 1
    assert assert_invariant(backend_conn, uid) == (50, 0)
