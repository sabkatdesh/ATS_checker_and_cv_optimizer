"""The fake against the scenarios of tests/remote/test_credit_functions.py."""

from collections.abc import Callable

import pytest

from app.domain.common import uuid7
from app.domain.credits.errors import AlreadySettled, CreditsRejected, InsufficientCredits
from tests.fakes.memory_credit_ops import MemoryCreditOps
from tests.fakes.memory_repos import MemoryCreditRepo

UID, OTHER = uuid7(), uuid7()
SID = uuid7()


@pytest.fixture
def credits() -> MemoryCreditRepo:
    return MemoryCreditRepo()


@pytest.fixture
def ops(credits) -> MemoryCreditOps:
    credits.grant(UID, 100, "adjustment", "fund")
    return MemoryCreditOps(credits)


def invariant(credits: MemoryCreditRepo, uid: str = UID) -> tuple[int, int]:
    rows = [r for r in credits.ledger_rows if r["user_id"] == uid]
    sums = sum(r["delta_balance"] for r in rows), sum(r["delta_held"] for r in rows)
    assert sums == credits.balance(uid)
    return sums


def rejected(code: str, call: Callable[[], object]) -> None:
    with pytest.raises(CreditsRejected) as ei:
        call()
    assert ei.value.code == code


def upgrade(ops: MemoryCreditOps, amount: int, key: str, uid: str = UID) -> int:
    return ops.tier_upgrade(uid, SID, "standard", "premium", amount, key)


@pytest.mark.parametrize("key", [None, "", "   "], ids=["null", "empty", "blank"])
def test_blank_idempotency_key_rejected(ops, key):
    rejected("INVALID_IDEMPOTENCY_KEY", lambda: ops.reserve(UID, SID, 1, key))
    rejected("INVALID_IDEMPOTENCY_KEY", lambda: ops.settle(uuid7(), 0, key))
    rejected("INVALID_IDEMPOTENCY_KEY", lambda: upgrade(ops, 1, key))


@pytest.mark.parametrize("amount", [0, -1])
def test_non_positive_amounts_rejected(ops, amount):
    rejected("INVALID_AMOUNT", lambda: ops.reserve(UID, SID, amount, "r"))
    rejected("INVALID_AMOUNT", lambda: upgrade(ops, amount, "t"))


def test_reserve_holds_and_replay_returns_the_same_reservation(ops, credits):
    res = ops.reserve(UID, SID, 30, "r")
    assert ops.reserve(UID, SID, 30, "r") == res
    assert invariant(credits) == (100, 30)
    assert len(credits.ledger_rows) == 2


def test_idempotency_mismatch_cross_kind_and_cross_user(ops, credits):
    credits.grant(UID, 10, "adjustment", "m")
    before = len(credits.ledger_rows)
    rejected("IDEMPOTENCY_MISMATCH", lambda: ops.reserve(UID, SID, 5, "m"))
    rejected("IDEMPOTENCY_MISMATCH", lambda: upgrade(ops, 5, "m"))
    ops.reserve(UID, SID, 5, "res")
    rejected("IDEMPOTENCY_MISMATCH", lambda: ops.reserve(OTHER, SID, 5, "res"))
    with pytest.raises(ValueError, match="IDEMPOTENCY_MISMATCH"):
        credits.grant(UID, 5, "adjustment", "res")  # a reserve key replayed as a grant
    assert credits.balance(OTHER) == (0, 0)
    assert len(credits.ledger_rows) == before + 1
    invariant(credits)


def test_reserve_insufficient_leaves_no_ledger_row(ops, credits):
    with pytest.raises(InsufficientCredits) as ei:
        ops.reserve(UID, SID, 101, "big")
    assert ei.value.required == 101
    assert len(credits.ledger_rows) == 1
    assert invariant(credits) == (100, 0)
    assert ops.open_reservation(UID, SID) is None
    assert ops.reserve(UID, SID, 100, "big")  # the key was not burned
    with pytest.raises(InsufficientCredits):
        ops.reserve(OTHER, SID, 1, "nobalance")


def test_settle_capture_bounds(ops, credits):
    res = ops.reserve(UID, SID, 30, "r")
    rejected("INVALID_AMOUNT", lambda: ops.settle(res, 31, "over"))
    rejected("INVALID_AMOUNT", lambda: ops.settle(res, -1, "neg"))
    rejected("INVALID_RESERVATION", lambda: ops.settle(None, 0, "none"))
    rejected("RESERVATION_NOT_FOUND", lambda: ops.settle(uuid7(), 0, "missing"))
    ops.settle(res, 30, "ok")
    with pytest.raises(AlreadySettled):
        ops.settle(res, 0, "again")  # a different key cannot re-settle
    assert invariant(credits) == (70, 0)


@pytest.mark.parametrize(
    ("capture", "status"), [(30, "captured"), (12, "partial"), (0, "released")]
)
def test_settle_keeps_invariant_and_replay_is_noop(ops, credits, capture, status):
    res = ops.reserve(UID, SID, 30, "r")
    ops.settle(res, capture, "s")
    after = invariant(credits)
    assert after == (100 - capture, 0)
    count = len(credits.ledger_rows)
    ops.settle(res, capture, "s")
    assert invariant(credits) == after
    assert len(credits.ledger_rows) == count
    row = ops.open_reservation(UID, SID)
    assert row is not None
    assert (row.id, row.amount, row.captured, row.status) == (res, 30, capture, status)


def test_settle_writes_capture_and_release_keys(ops, credits):
    ops.settle(ops.reserve(UID, SID, 30, "r"), 12, "s")
    assert [r["idempotency_key"] for r in credits.ledger_rows[-2:]] == ["s:capture", "s:release"]


def test_settle_key_collision_is_already_settled_and_writes_nothing(ops, credits):
    ops.settle(ops.reserve(UID, SID, 10, "r1"), 10, "same")
    second = ops.reserve(UID, SID, 10, "r2")
    count = len(credits.ledger_rows)
    with pytest.raises(AlreadySettled):
        ops.settle(second, 4, "same")
    assert len(credits.ledger_rows) == count
    assert invariant(credits) == (90, 10)


def test_invariant_sum_matches_balance(ops, credits):
    ops.settle(ops.reserve(UID, SID, 30, "r"), 20, "s")
    assert upgrade(ops, 10, "t") == 70
    assert upgrade(ops, 10, "t") == 70  # replay charges once
    credits.grant(UID, 5, "purchase", "g")
    ops.reserve(UID, SID, 15, "open")
    assert invariant(credits) == (75, 15)
    with pytest.raises(InsufficientCredits) as ei:
        upgrade(ops, 61, "big")  # 75 - 15 held = 60
    assert ei.value.required == 61
    assert invariant(credits) == (75, 15)
    assert credits.ledger_rows[-3]["reason"] == "standard->premium"


def test_open_reservation_is_the_newest_and_scoped_by_user(ops):
    ops.settle(ops.reserve(UID, SID, 5, "r1"), 0, "s1")
    newest = ops.reserve(UID, SID, 6, "r2")
    row = ops.open_reservation(UID, SID)
    assert row is not None and row.id == newest
    assert ops.open_reservation(OTHER, SID) is None
    assert ops.open_reservation(UID, uuid7()) is None


def test_ledger_page_is_newest_first_and_resumes_after_the_cursor(ops, credits):
    ops.settle(ops.reserve(UID, SID, 30, "r"), 12, "s")
    credits.grant(OTHER, 1, "adjustment", "other")
    first = ops.ledger_page(UID, None, 2)
    assert [r["kind"] for r in first] == ["release", "capture"]
    assert set(first[0]) == {
        "id",
        "kind",
        "delta_balance",
        "delta_held",
        "reason",
        "session_id",
        "created_at",
    }
    rest = ops.ledger_page(UID, (first[-1]["created_at"], first[-1]["id"]), 10)
    assert [r["kind"] for r in rest] == ["reserve", "adjustment"]
