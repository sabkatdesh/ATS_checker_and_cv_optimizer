"""The one-transaction start: session, reservation and daily cap on the real database."""

from datetime import UTC, datetime, timedelta
from functools import partial

import pytest

from app.adapters.db.generation_start_repo import PgGenerationStartRepo
from app.domain.credits.errors import DailyLimitReached, InsufficientCredits
from app.ports.credits import Started
from tests.remote._credit_helpers import (
    app_container,
    insert_session_row,
    ledger_rows,
    new_session,
    race_behind_lock,
    reservations,
    session_count,
    session_row,
    wide_pool,
)
from tests.remote._helpers import Conn, assert_invariant, grant, new_key

USER_LOCK_SEED = 0


def test_start_stores_the_session_and_holds_its_price(
    user_a, backend_conn: Conn, backend_pool, remote_env
) -> None:
    uid = user_a.id
    grant(backend_conn, uid, 20, new_key("m5-start"))
    new = new_session(uid, price=13)

    started = app_container(backend_pool, remote_env).credits_service.start(new)

    row = session_row(backend_conn, new.session_id)
    assert row is not None
    assert (str(row["user_id"]), row["status"], row["template_id"]) == (uid, "running", "classic")
    assert (row["paid_tier"], row["price_credits"]) == ("standard", 13)
    assert (row["jd_text"], row["source_cv"], row["options"]) == (
        new.jd_text,
        new.source_cv,
        new.options,
    )
    assert reservations(backend_conn, uid) == [
        {
            "id": started.reservation_id,
            "session_id": new.session_id,
            "amount": 13,
            "captured": 0,
            "status": "held",
        }
    ]
    held = [r for r in ledger_rows(backend_conn, uid) if r["kind"] == "reserve"]
    assert [(r["delta_held"], r["idempotency_key"]) for r in held] == [
        (13, f"reserve:{new.session_id}")
    ]
    assert started.available == 7
    assert assert_invariant(backend_conn, uid) == (20, 13)


def test_insufficient_credits_leave_no_session(
    user_a, backend_conn: Conn, backend_pool, remote_env
) -> None:
    uid = user_a.id
    grant(backend_conn, uid, 7, new_key("m5-poor"))
    before = ledger_rows(backend_conn, uid)
    new = new_session(uid, price=8)

    with pytest.raises(InsufficientCredits) as exc:
        app_container(backend_pool, remote_env).credits_service.start(new)

    assert exc.value.required == 8
    assert session_row(backend_conn, new.session_id) is None
    assert session_count(backend_conn, uid) == 0
    assert reservations(backend_conn, uid) == []
    assert ledger_rows(backend_conn, uid) == before
    assert assert_invariant(backend_conn, uid) == (7, 0)


def test_count_skips_failed_and_earlier_sessions(user_a, backend_conn: Conn, backend_pool) -> None:
    uid = user_a.id
    day_start = datetime.now(UTC) - timedelta(hours=1)
    insert_session_row(backend_conn, uid, "succeeded")
    insert_session_row(backend_conn, uid, "cancelled")
    insert_session_row(backend_conn, uid, "failed")
    insert_session_row(backend_conn, uid, "succeeded", created_at=day_start - timedelta(seconds=1))
    assert PgGenerationStartRepo(backend_pool).count_today(uid, day_start) == 2


def test_cap_holds_under_six_concurrent_starts(user_a, backend_conn: Conn, remote_env) -> None:
    uid = user_a.id
    grant(backend_conn, uid, 100, new_key("m5-cap"))
    day_start = datetime.now(UTC) - timedelta(hours=1)
    news = [new_session(uid) for _ in range(6)]
    with wide_pool(remote_env) as pool:
        repo = PgGenerationStartRepo(pool)
        calls = [partial(repo.start, n, 8, f"reserve:{n.session_id}", 5, day_start) for n in news]
        results = race_behind_lock(backend_conn, uid, USER_LOCK_SEED, calls)

    refused = [i for i, r in enumerate(results) if isinstance(r, DailyLimitReached)]
    assert len(refused) == 1, [type(r).__name__ for r in results]
    assert sum(isinstance(r, Started) for r in results) == 5
    assert session_count(backend_conn, uid) == 5
    assert session_row(backend_conn, news[refused[0]].session_id) is None
    assert len(reservations(backend_conn, uid)) == 5
    assert assert_invariant(backend_conn, uid) == (100, 40)
