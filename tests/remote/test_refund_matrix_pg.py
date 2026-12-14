"""Every refund rule, settled by settle_session on the real functions and read back from the
ledger. The expected captures are written out here, not computed by the code under test."""

import threading
from typing import Any, get_args

import pytest
import structlog
from structlog.testing import capture_logs

from app.adapters.db.credit_ops_repo import PgCreditOpsRepo
from app.container import Container
from app.domain.common import uuid7
from app.domain.credits.refund_policy import Progress
from app.services.settlement import settle_session
from tests.remote._credit_helpers import app_container, ledger_rows, reservations, wide_pool
from tests.remote._helpers import (
    Conn,
    assert_invariant,
    balance,
    grant,
    insert_session,
    new_key,
    reserve,
)

# price -> captured when a run stops after the rewrite started (the user gets half back, up).
AFTER_REWRITE = {8: 4, 13: 6, 20: 10}


def _rows() -> list[tuple[int, str, str, int]]:
    out = []
    for price, after_rewrite in AFTER_REWRITE.items():
        for progress in get_args(Progress):
            out.append((price, "succeeded", progress, price))
            out.append((price, "failed", progress, 0))
            out.append((price, "ineligible", progress, 2))
        for outcome in ("cancelled", "expired"):
            out.append((price, outcome, "not_analysed", 0))
            out.append((price, outcome, "analysed", 2))
            out.append((price, outcome, "rewrite_started", after_rewrite))
    # The analysis fee never exceeds the price.
    out.append((1, "ineligible", "analysed", 1))
    out.append((1, "cancelled", "analysed", 1))
    return out


@pytest.fixture(autouse=True)
def _fresh_structlog():
    structlog.reset_defaults()


@pytest.fixture(scope="module")
def funded(session_users, backend_conn: Conn) -> str:
    user = session_users(confirmed=True)
    grant(backend_conn, user.id, 5000, new_key("m5-matrix"))
    return user.id


@pytest.fixture(scope="module")
def container(backend_pool, remote_env) -> Container:
    return app_container(backend_pool, remote_env)


def _held(conn: Conn, uid: str, price: int) -> tuple[str, str]:
    """(session_id, reservation_id) for a fresh hold of `price`."""
    sid = insert_session(conn, uid, "running")
    return sid, reserve(conn, uid, sid, price, f"reserve:{sid}")


def _assert_settled(conn: Conn, uid: str, rid: str, price: int, capture: int) -> None:
    res = next(r for r in reservations(conn, uid) if r["id"] == rid)
    status = "captured" if capture == price else "released" if capture == 0 else "partial"
    assert (res["captured"], res["status"]) == (capture, status)
    pair = {
        r["kind"]: (r["delta_balance"], r["delta_held"], r["idempotency_key"])
        for r in ledger_rows(conn, uid)
        if r["reservation_id"] == rid and r["kind"] != "reserve"
    }
    expected: dict[str, Any] = {}
    if capture:
        expected["capture"] = (-capture, -capture, f"settle:{rid}:capture")
    if price - capture:
        expected["release"] = (0, -(price - capture), f"settle:{rid}:release")
    assert pair == expected


@pytest.mark.parametrize(("price", "outcome", "progress", "capture"), _rows())
def test_refund_row(
    funded: str, container: Container, backend_conn: Conn, price, outcome, progress, capture
) -> None:
    start, held = balance(backend_conn, funded)
    sid, rid = _held(backend_conn, funded, price)

    assert settle_session(container, funded, sid, outcome, progress) == capture

    _assert_settled(backend_conn, funded, rid, price, capture)
    assert assert_invariant(backend_conn, funded) == (start - capture, held)


def test_undelivered_cover_letter_is_not_charged(
    funded: str, container: Container, backend_conn: Conn
) -> None:
    start, _ = balance(backend_conn, funded)
    sid, rid = _held(backend_conn, funded, 13)
    captured = settle_session(
        container, funded, sid, "succeeded", "rewrite_started", cover_letter_undelivered=True
    )
    assert captured == 8
    _assert_settled(backend_conn, funded, rid, 13, 8)
    assert balance(backend_conn, funded)[0] == start - 8


def test_second_settlement_changes_nothing(
    funded: str, container: Container, backend_conn: Conn
) -> None:
    sid, rid = _held(backend_conn, funded, 8)
    assert settle_session(container, funded, sid, "cancelled", "rewrite_started") == 4
    before = ledger_rows(backend_conn, funded), balance(backend_conn, funded)
    with capture_logs() as logs:
        assert settle_session(container, funded, sid, "succeeded", "rewrite_started") is None
    assert [e["event"] for e in logs] == ["credits.already_settled"]
    assert (ledger_rows(backend_conn, funded), balance(backend_conn, funded)) == before
    _assert_settled(backend_conn, funded, rid, 8, 4)


def test_session_without_a_reservation_settles_nothing(
    funded: str, container: Container, backend_conn: Conn
) -> None:
    before = ledger_rows(backend_conn, funded)
    assert settle_session(container, funded, uuid7(), "failed", "not_analysed") is None
    assert ledger_rows(backend_conn, funded) == before


class _BothReadHeld(PgCreditOpsRepo):
    """Both settlers see the hold before either settles: the worst interleaving."""

    def __init__(self, pool: Any) -> None:
        super().__init__(pool)
        self._gate = threading.Barrier(2, timeout=20)

    def open_reservation(self, user_id: str, session_id: str):
        row = super().open_reservation(user_id, session_id)
        self._gate.wait()
        return row


def test_concurrent_settlements_write_one_pair(user_a, backend_conn: Conn, remote_env) -> None:
    uid = user_a.id
    grant(backend_conn, uid, 100, new_key("m5-settle-race"))
    sid, rid = _held(backend_conn, uid, 8)
    with wide_pool(remote_env) as pool:
        c = app_container(pool, remote_env, credit_ops=_BothReadHeld(pool))
        threads = [
            threading.Thread(target=settle_session, args=(c, uid, sid, outcome, "rewrite_started"))
            for outcome in ("succeeded", "cancelled")
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        assert not any(t.is_alive() for t in threads)

    # Which one wins is not fixed; exactly one capture/release pair exists.
    capture = next(r for r in reservations(backend_conn, uid) if r["id"] == rid)["captured"]
    assert capture in (8, 4)
    _assert_settled(backend_conn, uid, rid, 8, capture)
    kinds = [r["kind"] for r in ledger_rows(backend_conn, uid)]
    assert kinds.count("capture") == 1 and kinds.count("release") == (1 if capture == 4 else 0)
    assert assert_invariant(backend_conn, uid) == (100 - capture, 0)
