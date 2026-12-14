"""Ledger paging on real timestamptz values: microseconds, and rows tied on created_at."""

from app.adapters.db.credit_ops_repo import PgCreditOpsRepo
from app.api.ledger_cursor import decode_cursor, encode_cursor
from tests.remote._helpers import (
    Conn,
    grant,
    insert_session,
    new_key,
    reserve,
    settle,
)

_ORDER = (
    "select id, created_at from public.credit_ledger where user_id = %s "
    "order by created_at desc, id desc"
)


def _history(conn: Conn, uid: str) -> None:
    """Partial settles write capture+release at one timestamp; the block at the end writes
    four rows at another."""
    grant(conn, uid, 100, new_key("m5-page"))
    sid = insert_session(conn, uid)
    for _ in range(2):
        settle(conn, reserve(conn, uid, sid, 10, new_key("m5-page-r")), 4, new_key("m5-page-s"))
    with conn.transaction():  # now() is the transaction's start time
        for _ in range(4):
            grant(conn, uid, 1, new_key("m5-page-tied"))


def _walk(repo: PgCreditOpsRepo, uid: str, size: int) -> list[int]:
    """Every page, passing the cursor through its encoded form as the API does."""
    seen: list[int] = []
    before = None
    while True:
        rows = repo.ledger_page(uid, before, size)
        seen.extend(r["id"] for r in rows)
        assert len(seen) <= 100, "the cursor does not advance"
        if len(rows) < size:
            return seen
        before = decode_cursor(encode_cursor(rows[-1]["created_at"], rows[-1]["id"]))


def test_pages_neither_skip_nor_repeat_tied_rows(user_a, backend_conn: Conn, backend_pool) -> None:
    uid = user_a.id
    _history(backend_conn, uid)
    rows = backend_conn.execute(_ORDER, (uid,)).fetchall()
    expected = [r["id"] for r in rows]
    stamps = [r["created_at"] for r in rows]
    assert len(expected) == 11
    assert len(set(stamps)) == 6  # 1 + 2 x (reserve, capture+release) + the block of four
    assert any(s.microsecond % 1000 for s in stamps)  # finer than milliseconds

    repo = PgCreditOpsRepo(backend_pool)
    for size in (1, 2, 3, 5, 100):
        assert _walk(repo, uid, size) == expected, size


def test_another_users_cursor_returns_only_own_rows(
    user_a, user_b, backend_conn: Conn, backend_pool
) -> None:
    grant(backend_conn, user_b.id, 3, new_key("m5-theirs-old"))  # older than a's row
    grant(backend_conn, user_a.id, 5, new_key("m5-mine"))
    grant(backend_conn, user_b.id, 7, new_key("m5-theirs"))  # newer than a's row
    repo = PgCreditOpsRepo(backend_pool)
    theirs = repo.ledger_page(user_b.id, None, 1)[0]
    page = repo.ledger_page(user_a.id, (theirs["created_at"], theirs["id"]), 10)
    assert [r["delta_balance"] for r in page] == [5]
