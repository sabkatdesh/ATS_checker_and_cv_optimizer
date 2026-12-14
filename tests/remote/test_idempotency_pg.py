"""PgIdempotencyStore on the real table, and a double-submitted start through run_idempotent."""

from datetime import UTC, datetime
from functools import partial

from app.adapters.db.idempotency_repo import PgIdempotencyStore
from app.api.errors import AppError
from app.api.idempotency import run_idempotent
from app.domain.common import uuid7
from app.ports.idempotency import InProgress, Mismatch, New, Replay
from tests.remote._credit_helpers import (
    app_container,
    new_session,
    reservations,
    run_together,
    session_count,
    wide_pool,
)
from tests.remote._helpers import Conn, assert_invariant, grant, new_key, scalar

ROUTE = "POST /sessions/start"
# About 14 years: the purge is global, so it must reach only the row this test dates 2000.
PURGE_HOURS = 24 * 365 * 14


def test_begin_complete_replay_and_mismatch(user_a, backend_pool) -> None:
    store, uid, key = PgIdempotencyStore(backend_pool), user_a.id, f"m5test-{uuid7()}"
    assert store.begin(uid, key, ROUTE, "h1") == New()
    assert store.begin(uid, key, ROUTE, "h1") == InProgress()
    body = {"thread_id": uuid7(), "nested": {"n": 1, "list": [True, None]}, "text": "বাংলা"}
    store.complete(uid, key, 202, body)
    assert store.begin(uid, key, ROUTE, "h1") == Replay(202, body)
    assert store.begin(uid, key, ROUTE, "h2") == Mismatch()
    assert store.begin(uid, key, "POST /sessions/{id}/cancel", "h1") == Mismatch()


def test_release_frees_the_key(user_a, backend_pool) -> None:
    store, uid, key = PgIdempotencyStore(backend_pool), user_a.id, f"m5test-{uuid7()}"
    assert store.begin(uid, key, ROUTE, "h1") == New()
    store.release(uid, key)
    assert store.begin(uid, key, ROUTE, "h2") == New()


def test_keys_are_per_user(user_a, user_b, backend_pool) -> None:
    store, key = PgIdempotencyStore(backend_pool), f"m5test-{uuid7()}"
    assert store.begin(user_a.id, key, ROUTE, "h1") == New()
    store.complete(user_a.id, key, 202, {"owner": "a"})
    assert store.begin(user_b.id, key, ROUTE, "h1") == New()
    store.release(user_b.id, key)  # releases only b's row
    assert store.begin(user_a.id, key, ROUTE, "h1") == Replay(202, {"owner": "a"})


def test_purge_removes_only_old_keys(user_a, backend_conn: Conn, backend_pool) -> None:
    store, uid = PgIdempotencyStore(backend_pool), user_a.id
    fresh, old = f"m5test-{uuid7()}", f"m5test-{uuid7()}"
    store.begin(uid, fresh, ROUTE, "h")
    backend_conn.execute(
        "insert into public.idempotency_keys (user_id, key, created_at) values (%s, %s, %s)",
        (uid, old, datetime(2000, 1, 1, tzinfo=UTC)),
    )
    others = (
        "select count(*) from public.idempotency_keys "
        "where created_at < now() - make_interval(hours => %s) and user_id <> %s"
    )
    assert scalar(backend_conn, others, (PURGE_HOURS, uid)) == 0, "the purge would hit others"
    assert store.purge_older_than(PURGE_HOURS) == 1
    sql = "select array_agg(key) from public.idempotency_keys where user_id = %s"
    assert scalar(backend_conn, sql, (uid,)) == [fresh]


def test_concurrent_begin_has_one_winner(user_a, remote_env) -> None:
    uid, key = user_a.id, f"m5test-{uuid7()}"
    with wide_pool(remote_env) as pool:
        store = PgIdempotencyStore(pool)
        results = run_together(5, lambda _i: store.begin(uid, key, ROUTE, "h"))
    assert results.count(New()) == 1 and results.count(InProgress()) == 4, results


def test_double_submitted_start_creates_one_session(user_a, backend_conn: Conn, remote_env) -> None:
    uid, key = user_a.id, str(uuid7())
    grant(backend_conn, uid, 100, new_key("m5-double"))
    with wide_pool(remote_env) as pool:
        c = app_container(pool, remote_env)

        def start() -> tuple[int, dict]:
            new = new_session(uid)
            c.credits_service.start(new)
            return 202, {"thread_id": new.session_id}

        submit = partial(run_idempotent, c, uid, key, ROUTE, {"jd": "x"}, start, required=True)
        results = run_together(2, lambda _i: submit())
        replay = submit()

    stored = [r.body for r in results if not isinstance(r, BaseException)]
    refused = [r for r in results if isinstance(r, BaseException)]
    assert stored and all(body == replay.body for body in stored), results
    assert all(isinstance(r, AppError) and r.code == "IDEMPOTENCY_IN_PROGRESS" for r in refused)
    assert replay.status_code == 202
    assert session_count(backend_conn, uid) == 1
    assert len(reservations(backend_conn, uid)) == 1
    assert assert_invariant(backend_conn, uid) == (100, 8)
