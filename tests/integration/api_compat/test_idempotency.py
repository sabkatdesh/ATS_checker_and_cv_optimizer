"""Idempotency-Key: the route helper on its own, then each route that honours the header."""

import json
from datetime import UTC, datetime

import pytest

from app.api.errors import AppError
from app.api.idempotency import run_idempotent
from app.config.settings import AppSettings
from app.container import Container
from app.ports.idempotency import InProgress, New, Replay
from tests.fakes.backend import auth_header
from tests.fakes.fake_auth import TOKEN_B, USER_A, USER_B
from tests.fakes.job_worker import seed_job
from tests.fakes.memory_idempotency import MemoryIdempotencyStore

KEY = "key-0001-abcd"
ROUTE = "POST /things/{id}"
T1 = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b"


@pytest.fixture
def store() -> MemoryIdempotencyStore:
    return MemoryIdempotencyStore()


@pytest.fixture
def container(store) -> Container:
    return Container(AppSettings(_env_file=None, env="test"), idempotency=store)


class Handler:
    def __init__(self, status: int = 202, error: Exception | None = None) -> None:
        self.status = status
        self.error = error
        self.calls = 0

    def __call__(self) -> tuple[int, dict]:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.status, {"n": self.calls, "b": 1, "a": "x"}


def _run(container, handler, *, user=USER_A, key=KEY, payload=None, route=ROUTE, required=True):
    return run_idempotent(
        container, user, key, route, payload or {"id": "1"}, handler, required=required
    )


def _body(response):
    return json.loads(response.body)


def _code(excinfo):
    return excinfo.value.status, excinfo.value.code


def test_replay_returns_identical_body_and_status(container):
    handler = Handler()
    first, second = _run(container, handler), _run(container, handler)
    assert (second.status_code, _body(second)) == (first.status_code, _body(first))
    assert first.status_code == 202
    assert handler.calls == 1


def test_same_key_different_body_422(container):
    handler = Handler()
    _run(container, handler)
    with pytest.raises(AppError) as e:
        _run(container, handler, payload={"id": "2"})
    assert _code(e) == (422, "IDEMPOTENCY_MISMATCH")
    assert handler.calls == 1


def test_same_key_on_another_route_422(container):
    _run(container, Handler())
    with pytest.raises(AppError) as e:
        _run(container, Handler(), route="POST /other")
    assert _code(e) == (422, "IDEMPOTENCY_MISMATCH")


def test_payload_key_order_does_not_change_the_hash(container):
    handler = Handler()
    _run(container, handler, payload={"a": 1, "b": {"c": 2, "d": 3}})
    _run(container, handler, payload={"b": {"d": 3, "c": 2}, "a": 1})
    assert handler.calls == 1


def test_in_progress_409(container, store):
    def concurrent() -> tuple[int, dict]:
        with pytest.raises(AppError) as e:
            _run(container, Handler())
        assert _code(e) == (409, "IDEMPOTENCY_IN_PROGRESS")
        assert e.value.extras == {"retry_after": 1}
        return 200, {}

    assert _run(container, concurrent).status_code == 200


@pytest.mark.parametrize(
    "error", [AppError("NOPE", 402, "No"), RuntimeError("boom")], ids=["app_error", "crash"]
)
def test_error_releases_key_so_retry_runs(container, error):
    with pytest.raises(type(error)) as e:
        _run(container, Handler(error=error))
    assert e.value is error
    retry = Handler()
    assert _run(container, retry).status_code == 202
    assert retry.calls == 1


@pytest.mark.parametrize("status", [400, 503])
def test_non_2xx_result_is_not_stored(container, status):
    assert _run(container, Handler(status=status)).status_code == status
    retry = Handler()
    assert _run(container, retry).status_code == 202
    assert retry.calls == 1


def test_missing_required_key_400(container):
    handler = Handler()
    with pytest.raises(AppError) as e:
        _run(container, handler, key=None)
    assert _code(e) == (400, "IDEMPOTENCY_KEY_REQUIRED")
    assert handler.calls == 0


def test_missing_optional_key_runs_every_time(container, store):
    handler = Handler()
    _run(container, handler, key=None, required=False)
    assert _run(container, handler, key=None, required=False).status_code == 202
    assert handler.calls == 2
    assert store.rows == {}


@pytest.mark.parametrize(
    "key", ["", "short", "x" * 65, "has space 123", "under_score_1", "a" * 8 + "\n"]
)
@pytest.mark.parametrize("required", [True, False])
def test_invalid_key_400(container, key, required):
    handler = Handler()
    with pytest.raises(AppError) as e:
        _run(container, handler, key=key, required=required)
    assert _code(e) == (400, "IDEMPOTENCY_KEY_INVALID")
    assert handler.calls == 0


@pytest.mark.parametrize("key", ["a" * 8, "A-9" * 21 + "z"])
def test_boundary_length_keys_are_accepted(container, key):
    assert _run(container, Handler(), key=key).status_code == 202


def test_keys_are_per_user(container):
    handler = Handler()
    _run(container, handler)
    other = _run(container, handler, user=USER_B, payload={"id": "2"})
    assert _body(other)["n"] == 2


def test_a_failed_store_write_keeps_the_key_and_returns_the_result(container, store):
    """The handler already ran: releasing the key would let a retry run it twice."""
    store.fail_complete = True
    assert _run(container, Handler()).status_code == 202
    assert isinstance(store.begin(USER_A, KEY, ROUTE, _stored_hash(store)), InProgress)


@pytest.mark.parametrize("bad", [object(), float("nan")], ids=["type", "nan"])
def test_an_unbuildable_response_releases_the_key(container, store, bad):
    """Nothing that cannot be sent may be stored, and the key must not stay held."""
    with pytest.raises((TypeError, ValueError)):
        _run(container, lambda: (200, {"x": bad}))
    assert store.rows == {}


def test_a_failed_release_does_not_hide_the_handler_error(container, store):
    store.fail_release = True
    with pytest.raises(RuntimeError, match="boom"):
        _run(container, Handler(error=RuntimeError("boom")))


def _stored_hash(store):
    return store.rows[(USER_A, KEY)].request_hash


def test_memory_store_purges_only_old_rows(store):
    assert isinstance(store.begin(USER_A, "old-key-1", ROUTE, "h"), New)
    store.complete(USER_A, "old-key-1", 200, {})
    assert isinstance(store.begin(USER_A, "old-key-1", ROUTE, "h"), Replay)
    store.age(USER_A, "old-key-1", hours=25)
    store.begin(USER_A, "new-key-1", ROUTE, "h")
    assert store.purge_older_than(24) == 1
    assert list(store.rows) == [(USER_A, "new-key-1")]


# --- routes -----------------------------------------------------------------------------


def _headers(key=KEY, token=None):
    base = auth_header(token) if token else auth_header()
    return {**base, "Idempotency-Key": key}


def _reply(client, text="answers", headers=None):
    return client.post(
        f"/sessions/{T1}/reply", json={"user_qna": text}, headers=headers or _headers()
    )


def _cover(client, tone="formal"):
    return client.post(
        f"/sessions/{T1}/cover-letter-options",
        json={"tone": tone, "length": "short"},
        headers=_headers(),
    )


def _verify(backend, user_id):
    backend.profiles.bonus[user_id] = {"verified": datetime(2026, 11, 20, tzinfo=UTC)}


def _claim(client, headers=None):
    return client.post("/billing/claim-signup-bonus", headers=headers or _headers())


def test_reply_replays_and_resumes_once(client, backend):
    backend.sessions.seed(USER_A, T1, status="awaiting_input", awaiting_kind="questions")
    seed_job(backend, USER_A, T1, "awaiting_input", awaiting_kind="questions")
    first, second = _reply(client), _reply(client)
    assert (second.status_code, second.json()) == (first.status_code, first.json())
    assert first.status_code == 200
    assert [c[0] for c in backend.pipeline.calls].count("resume") == 1
    changed = _reply(client, text="other")
    assert (changed.status_code, changed.json()["code"]) == (422, "IDEMPOTENCY_MISMATCH")


def test_reply_rejection_releases_the_key(client, backend):
    backend.sessions.seed(USER_A, T1, status="running")
    assert _reply(client).status_code == 400
    assert backend.idempotency.rows == {}


def test_reply_with_a_bad_key_400_and_does_nothing(client, backend):
    backend.sessions.seed(USER_A, T1, status="awaiting_input", awaiting_kind="questions")
    r = _reply(client, headers=_headers(key="bad key"))
    assert (r.status_code, r.json()["code"]) == (400, "IDEMPOTENCY_KEY_INVALID")
    assert backend.pipeline.calls == []


def test_reply_without_login_is_401_before_the_key(client, backend):
    r = client.post(f"/sessions/{T1}/reply", json={}, headers={"Idempotency-Key": "bad key"})
    assert r.status_code == 401


def test_cover_letter_options_replays_and_resumes_once(client, backend):
    backend.sessions.seed(USER_A, T1, status="awaiting_input", awaiting_kind="cover_letter_options")
    seed_job(backend, USER_A, T1, "awaiting_input", awaiting_kind="cover_letter_options")
    first, second = _cover(client), _cover(client)
    assert (second.status_code, second.json()) == (first.status_code, first.json())
    assert first.status_code == 200
    assert [c[0] for c in backend.pipeline.calls].count("resume_cover_letter") == 1
    changed = _cover(client, tone="conversational")
    assert changed.json()["code"] == "IDEMPOTENCY_MISMATCH"


def test_claim_bonus_replays_the_first_answer(client, backend):
    _verify(backend, USER_A)
    first, second = _claim(client), _claim(client)
    assert first.json()["status"] == "granted"
    assert (second.status_code, second.json()) == (first.status_code, first.json())


def test_claim_bonus_keys_are_per_user(client, backend):
    _verify(backend, USER_A)
    _verify(backend, USER_B)
    assert _claim(client).json()["status"] == "granted"
    assert _claim(client, headers=_headers(token=TOKEN_B)).status_code == 200
    assert len(backend.idempotency.rows) == 2


def test_claim_bonus_refusal_releases_the_key(client, backend):
    assert _claim(client).status_code == 403
    _verify(backend, USER_A)
    assert _claim(client).json()["status"] == "granted"
