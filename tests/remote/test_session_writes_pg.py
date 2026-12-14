"""The conditional status writes a cancel relies on, and cancel itself, on the real table."""

from datetime import UTC, datetime, timedelta
from functools import partial

import pytest

from app.adapters.db.ledger_audit_repo import PgLedgerAuditRepo
from app.adapters.db.session_repo import PgSessionRepo
from app.services.cancel import cancel_session
from tests.remote._credit_helpers import (
    app_container,
    insert_session_row,
    reservations,
    run_together,
    session_row,
    wide_pool,
)
from tests.remote._helpers import (
    Conn,
    assert_invariant,
    grant,
    new_key,
    reserve,
)


def _state(conn: Conn, sid: str) -> tuple[str, str | None]:
    row = session_row(conn, sid)
    assert row is not None
    return row["status"], row["awaiting_kind"]


def test_update_if_status(user_a, user_b, backend_conn: Conn, backend_pool) -> None:
    repo, uid = PgSessionRepo(backend_pool), user_a.id
    sid = insert_session_row(backend_conn, uid, "running")
    assert repo.update_if_status(uid, sid, "awaiting_input", status="failed") is False
    assert repo.update_if_status(user_b.id, sid, "running", status="failed") is False
    assert _state(backend_conn, sid) == ("running", None)
    assert repo.update_if_status(uid, sid, "running", status="succeeded", score_after=81) is True
    assert repo.update_if_status(uid, sid, "running", status="failed") is False
    row = session_row(backend_conn, sid)
    assert row is not None and (row["status"], row["score_after"]) == ("succeeded", 81)


def test_transition_checks_status_and_kind(user_a, user_b, backend_conn, backend_pool) -> None:
    repo, uid = PgSessionRepo(backend_pool), user_a.id
    sid = insert_session_row(backend_conn, uid, "awaiting_input", awaiting_kind="questions")
    wrong_kind = "cover_letter_options"
    assert repo.transition(uid, sid, "awaiting_input", wrong_kind, "cancelled") is False
    assert repo.transition(uid, sid, "running", None, "cancelled") is False
    assert repo.transition(user_b.id, sid, "awaiting_input", "questions", "cancelled") is False
    assert _state(backend_conn, sid) == ("awaiting_input", "questions")
    assert repo.transition(uid, sid, "awaiting_input", "questions", "cancelled") is True
    assert _state(backend_conn, sid) == ("cancelled", None)


def test_concurrent_transitions_have_one_winner(user_a, backend_conn: Conn, remote_env) -> None:
    uid = user_a.id
    sid = insert_session_row(backend_conn, uid, "awaiting_input", awaiting_kind="questions")
    with wide_pool(remote_env) as pool:
        move = partial(PgSessionRepo(pool).transition, uid, sid, "awaiting_input", "questions")
        results = run_together(5, lambda _i: move("cancelled"))
    assert results.count(True) == 1 and results.count(False) == 4, results


def _held_session(conn: Conn, uid: str, status: str, price: int, **columns) -> tuple[str, str]:
    sid = insert_session_row(conn, uid, status, price_credits=price, **columns)
    return sid, reserve(conn, uid, sid, price, f"reserve:{sid}")


@pytest.mark.parametrize(
    ("kind", "price", "returned"),
    [("questions", 8, 6), ("cover_letter_options", 13, 7)],
)
def test_cancel_paused_session(
    user_a, backend_conn: Conn, backend_pool, remote_env, kind: str, price: int, returned: int
) -> None:
    uid = user_a.id
    grant(backend_conn, uid, 50, new_key("m5-cancel"))
    sid, _ = _held_session(backend_conn, uid, "awaiting_input", price, awaiting_kind=kind)
    c = app_container(backend_pool, remote_env)
    stale = c.sessions.get(uid, sid)
    assert stale is not None

    reply = (200, {"status": "cancelled", "credits_returned": returned})
    assert cancel_session(c, uid, stale) == reply
    assert _state(backend_conn, sid) == ("cancelled", None)
    assert assert_invariant(backend_conn, uid) == (50 - (price - returned), 0)
    # A second Stop that read the row before the first one finished: no second refund.
    assert cancel_session(c, uid, stale) == (200, {"status": "cancelled"})
    assert assert_invariant(backend_conn, uid) == (50 - (price - returned), 0)


def test_cancel_after_a_restart_refunds_the_orphaned_run(
    user_a, backend_conn: Conn, backend_pool, remote_env
) -> None:
    uid = user_a.id
    grant(backend_conn, uid, 50, new_key("m5-orphan"))
    old = datetime.now(UTC) - timedelta(hours=2)
    sid, rid = _held_session(backend_conn, uid, "running", 8, updated_at=old)
    audit = PgLedgerAuditRepo(backend_pool)
    assert rid in {h.reservation_id for h in audit.stuck_holds()}
    c = app_container(backend_pool, remote_env)  # a fresh process: no live run
    session = c.sessions.get(uid, sid)
    assert session is not None

    assert cancel_session(c, uid, session) == (200, {"status": "failed", "credits_returned": 8})

    assert _state(backend_conn, sid) == ("failed", None)
    assert [(r["status"], r["captured"]) for r in reservations(backend_conn, uid)] == [
        ("released", 0)
    ]
    assert assert_invariant(backend_conn, uid) == (50, 0)
    assert rid not in {h.reservation_id for h in audit.stuck_holds()}
