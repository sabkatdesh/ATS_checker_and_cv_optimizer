"""POST /sessions/start: price, template, daily cap and the reservation."""

from datetime import UTC, datetime

import pytest

from app.adapters.db.errors import DbUnavailable
from app.domain.credits.errors import CreditsRejected
from app.ports.queue import QueueUnavailable
from tests.fakes.backend import auth_header, fund, start_headers
from tests.fakes.fake_auth import USER_A, USER_B

JD = (
    "About the role: we are hiring a senior Python engineer to join our team. "
    "Responsibilities include building backend services. Requirements: five years of experience, "
    "strong skills, remote friendly. Benefits and salary are competitive. Candidates should apply. "
) * 3
PROFILE = {
    "full_name": "Test Person",
    "email": "test@example.com",
    "education": [{"degree": "BSc", "institution": "Example University"}],
}
# Asia/Dhaka is UTC+6: these are 23:59 on the 14th and 00:01 on the 15th there.
BEFORE_MIDNIGHT = datetime(2026, 12, 14, 17, 59, tzinfo=UTC)
AFTER_MIDNIGHT = datetime(2026, 12, 14, 18, 1, tzinfo=UTC)


@pytest.fixture
def ready(backend):
    backend.master_profiles.upsert_default(USER_A, dict(PROFILE))
    backend.templates.rows += [
        {"id": "sleek", "tier": "designed", "is_active": True},
        {"id": "luxe", "tier": "premium", "is_active": True},
        {"id": "retired", "tier": "premium", "is_active": False},
    ]
    fund(backend, USER_A, 100)
    backend.pipeline.next_nodes = ["await_answers"]  # a paused run keeps its hold
    return backend


def _start(client, headers=None, **body):
    return client.post(
        "/sessions/start",
        json={"job_description": JD, **body},
        headers=headers or start_headers(),
    )


def _available(backend):
    balance, held = backend.credits.balance(USER_A)
    return balance - held


def _freeze(client, backend, at):
    client.app.state.container.clock = lambda: at
    backend.generation_start.clock = lambda: at


def _nothing_started(backend):
    assert backend.sessions.rows == {}
    assert backend.pipeline.calls == []
    assert backend.credit_ops.reservations == {}


@pytest.mark.parametrize(("cover_letter", "price"), [(False, 8), (True, 13)])
def test_start_reserves_the_price(client, ready, cover_letter, price):
    r = _start(client, cover_letter=cover_letter)
    assert r.status_code == 202
    body = r.json()
    assert (body["price"], body["balance"]) == (price, 100 - price)
    assert body["status"] == "running"
    assert ready.credits.balance(USER_A) == (100, price)
    tid = body["thread_id"]
    reservation = ready.credit_ops.open_reservation(USER_A, tid)
    assert reservation is not None
    assert (reservation.amount, reservation.status) == (price, "held")
    assert ready.credits.ledger_rows[-1]["idempotency_key"] == f"reserve:{tid}"
    row = ready.sessions.raw(tid)
    assert (row["template_id"], row["paid_tier"], row["price_credits"]) == (
        "classic",
        "standard",
        price,
    )


@pytest.mark.parametrize(
    ("requested", "preferred", "used", "price"),
    [
        ("luxe", "sleek", "luxe", 12),
        (None, "sleek", "sleek", 10),
        (None, None, "classic", 8),
        (None, "no-such-template", "classic", 8),
        (None, "retired", "classic", 8),
        (None, 7, "classic", 8),
    ],
)
def test_template_choice_and_tier_price(client, ready, requested, preferred, used, price):
    ready.master_profiles.upsert_default(USER_A, {"preferred_template": preferred})
    body = {"template_id": requested} if requested else {}
    r = _start(client, **body)
    assert r.status_code == 202, r.text
    assert r.json()["price"] == price
    assert ready.sessions.raw(r.json()["thread_id"])["template_id"] == used


@pytest.mark.parametrize("template_id", ["no-such-template", "retired", ""])
def test_unknown_requested_template_422(client, ready, template_id):
    r = _start(client, template_id=template_id)
    assert r.status_code == 422
    assert r.json()["code"] == "TEMPLATE_UNKNOWN"
    _nothing_started(ready)


def test_price_changed_409_carries_the_server_price(client, ready):
    r = _start(client, quoted_price=1)
    assert r.status_code == 409
    assert (r.json()["code"], r.json()["price"]) == ("PRICE_CHANGED", 8)
    _nothing_started(ready)


def test_matching_quoted_price_starts(client, ready):
    assert _start(client, quoted_price=8).status_code == 202


def test_insufficient_credits_402_leaves_nothing_behind(client, backend):
    backend.master_profiles.upsert_default(USER_A, dict(PROFILE))
    fund(backend, USER_A, 5)
    r = _start(client)
    assert r.status_code == 402
    body = r.json()
    assert body["code"] == "INSUFFICIENT_CREDITS"
    assert (body["credits_required"], body["credits_available"]) == (8, 5)
    _nothing_started(backend)
    assert backend.credits.balance(USER_A) == (5, 0)


def test_the_key_is_free_again_after_a_top_up(client, backend):
    backend.master_profiles.upsert_default(USER_A, dict(PROFILE))
    headers = start_headers()
    assert _start(client, headers).status_code == 402
    fund(backend, USER_A, 100)
    assert _start(client, headers).status_code == 202


def test_start_without_idempotency_key_400(client, ready):
    r = _start(client, auth_header())
    assert r.status_code == 400
    assert r.json()["code"] == "IDEMPOTENCY_KEY_REQUIRED"
    _nothing_started(ready)


def test_same_key_twice_gives_one_session_and_the_same_body(client, ready):
    headers = start_headers()
    first = _start(client, headers)
    # A replay answers from the store even when the price has changed since.
    ready.templates.rows[0] = {"id": "classic", "tier": "premium", "is_active": True}
    second = _start(client, headers)
    assert (second.status_code, second.json()) == (202, first.json())
    assert len(ready.sessions.rows) == 1
    assert len(ready.credit_ops.reservations) == 1
    assert [c[0] for c in ready.pipeline.calls].count("run") == 1


def test_double_submit_while_the_first_is_running_409(client, ready):
    headers = start_headers()
    second = []
    real_start = ready.generation_start.start

    def start_then_resubmit(*args, **kwargs):
        ready.generation_start.start = real_start
        second.append(_start(client, headers))
        return real_start(*args, **kwargs)

    ready.generation_start.start = start_then_resubmit
    assert _start(client, headers).status_code == 202
    assert (second[0].status_code, second[0].json()["code"]) == (409, "IDEMPOTENCY_IN_PROGRESS")
    assert len(ready.sessions.rows) == 1
    assert len(ready.credit_ops.reservations) == 1


def test_sixth_start_of_a_never_paid_user_429_until_dhaka_midnight(client, ready):
    _freeze(client, ready, BEFORE_MIDNIGHT)
    for _ in range(5):
        assert _start(client).status_code == 202
    r = _start(client)
    assert r.status_code == 429
    assert r.json()["code"] == "DAILY_LIMIT_REACHED"
    assert r.json()["retry_after"] == 60
    assert len(ready.sessions.rows) == 5
    assert len(ready.credit_ops.reservations) == 5

    _freeze(client, ready, AFTER_MIDNIGHT)
    assert _start(client).status_code == 202


def test_failed_sessions_do_not_count_toward_the_cap(client, ready):
    _freeze(client, ready, BEFORE_MIDNIGHT)
    ready.pipeline.error = RuntimeError("boom")
    for _ in range(5):
        assert _start(client).status_code == 202
    ready.pipeline.error = None
    assert _start(client).status_code == 202


def test_another_users_sessions_do_not_count(client, ready):
    for _ in range(5):
        ready.sessions.seed(USER_B)
    assert _start(client).status_code == 202


def test_paid_user_has_no_cap(client, ready):
    ready.profiles.paid.add(USER_A)
    fund(ready, USER_A, 100)
    for _ in range(7):
        assert _start(client).status_code == 202


@pytest.mark.parametrize(
    ("code", "status", "api_code"),
    [
        ("IDEMPOTENCY_MISMATCH", 409, "CREDITS_CONFLICT"),
        ("INVALID_AMOUNT", 500, "CREDITS_ERROR"),
    ],
)
def test_ledger_rejections_at_start(client, ready, monkeypatch, code, status, api_code):
    sent = []
    monkeypatch.setattr("sentry_sdk.capture_message", lambda message, **k: sent.append(message))

    def rejected(*args, **kwargs):
        raise CreditsRejected(code)

    ready.generation_start.start = rejected
    headers = start_headers()
    r = _start(client, headers)
    assert (r.status_code, r.json()["code"]) == (status, api_code)
    assert code not in r.text
    conflict = api_code == "CREDITS_CONFLICT"
    assert sent == ["credits.idempotency_mismatch" if conflict else "credits.rejected"]
    assert ready.idempotency.rows == {}


def test_database_outage_503_frees_the_key(client, ready):
    def down(*args, **kwargs):
        raise DbUnavailable

    ready.generation_start.start = down
    r = _start(client)
    assert (r.status_code, r.json()["code"]) == (503, "DB_UNAVAILABLE")
    assert ready.idempotency.rows == {}


def test_unqueueable_run_returns_the_credits(client, ready):
    """The enqueue fails after the commit: the job and session fail and the hold goes back."""

    async def down(*args, **kwargs):
        raise QueueUnavailable("down")

    ready.queue.enqueue = down
    r = _start(client)
    assert (r.status_code, r.json()["code"]) == (503, "QUEUE_UNAVAILABLE")
    (row,) = ready.sessions.rows.values()
    assert row["status"] == "failed"
    (job,) = ready.jobs.rows.values()
    assert (job.status, job.error_code) == ("failed", "QUEUE_UNAVAILABLE")
    assert ready.credits.balance(USER_A) == (100, 0)
    assert ready.idempotency.rows == {}


def test_the_balance_comes_with_the_start(client, ready):
    """Nothing is read after the commit, so nothing can fail between it and the reply."""

    def down(user_id):
        raise DbUnavailable

    client.auto_drain = False
    real_start = ready.generation_start.start
    original = ready.credits.balance

    def start_then_lose_the_database(*args, **kwargs):
        started = real_start(*args, **kwargs)
        ready.credits.balance = down
        return started

    ready.generation_start.start = start_then_lose_the_database
    r = _start(client)
    ready.credits.balance = original
    assert (r.status_code, r.json()["balance"]) == (202, 92)
    client.drain()
    assert len(ready.credit_ops.reservations) == 1
    assert [c[0] for c in ready.pipeline.calls].count("run") == 1
