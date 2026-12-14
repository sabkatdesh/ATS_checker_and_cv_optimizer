"""The invariant and stuck-hold queries on real Postgres, as the role the nightly check uses.

The credit functions keep the three sources consistent and app_backend cannot write them, so
real drift cannot be made here. The drift query is instead run unchanged except that the three
table names point at rows given inline (a plain SELECT: nothing is written).
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.adapters.db import ledger_audit_repo
from app.adapters.db.ledger_audit_repo import PgLedgerAuditRepo
from app.domain.common import uuid7
from app.ports.credits import Drift, StuckHold
from tests.remote._credit_helpers import insert_session_row, ledger_rows
from tests.remote._helpers import (
    Conn,
    balance,
    grant,
    insert_session,
    new_key,
    reserve,
    scalar,
    settle,
    tier_upgrade,
)

TERMINAL = ("succeeded", "failed", "cancelled", "expired", "ineligible")
ACTIVE = ("draft", "queued", "running")


def test_role_bypasses_rls_and_sees_rows(user_a, backend_conn: Conn, backend_pool) -> None:
    """Without the bypass every audit query would return nothing and look clean."""
    bypass = "select rolbypassrls from pg_roles where rolname = current_user"
    assert scalar(backend_conn, bypass) is True
    for table in ("credit_balances", "credit_ledger", "credit_reservations", "cv_sessions"):
        sql = "select row_security_active(%s::regclass)"
        assert scalar(backend_conn, sql, (f"public.{table}",)) is False, table
    grant(backend_conn, user_a.id, 5, new_key("m5-rls"))
    with backend_pool.connection() as conn:
        row = conn.execute(
            "select count(*) as n from public.credit_ledger where user_id = %s", (user_a.id,)
        ).fetchone()
    assert row["n"] == 1


def test_real_activity_leaves_no_drift(user_a, backend_conn: Conn, backend_pool) -> None:
    uid = user_a.id
    grant(backend_conn, uid, 100, new_key("m5-clean"))
    sid = insert_session(backend_conn, uid)
    for capture in (0, 4, 10):
        res = reserve(backend_conn, uid, sid, 10, new_key("m5-clean-r"))
        settle(backend_conn, res, capture, new_key("m5-clean-s"))
    tier_upgrade(backend_conn, uid, sid, 4, new_key("m5-clean-t"))
    reserve(backend_conn, uid, sid, 8, new_key("m5-clean-open"))
    assert balance(backend_conn, uid) == (82, 8)
    assert [d for d in PgLedgerAuditRepo(backend_pool).balance_drift() if d.user_id == uid] == []


def test_every_drift_kind_is_reported(backend_pool, monkeypatch: pytest.MonkeyPatch) -> None:
    ids = sorted(uuid7() for _ in range(6))
    clean, wrong_balance, wrong_held, wrong_holds, no_row_ledger, no_row_hold = ids
    balances = {
        clean: (10, 3),
        wrong_balance: (11, 0),
        wrong_held: (10, 2),
        wrong_holds: (10, 2),
    }
    # (user, delta_balance, delta_held); the null user is an anonymised row and never drifts.
    ledger = [
        (clean, 10, 3),
        (wrong_balance, 10, 0),
        (wrong_held, 10, 0),
        (wrong_holds, 10, 2),
        (no_row_ledger, 7, 0),
        (None, 500, 500),
    ]
    # (user, amount, captured, status); a settled reservation is not an open hold.
    holds = [
        (clean, 3, 0, "held"),
        (clean, 9, 9, "captured"),
        (wrong_held, 2, 0, "held"),
        (no_row_hold, 4, 0, "held"),
    ]

    def values(rows: list[tuple]) -> str:
        return ", ".join(
            "("
            + ", ".join(
                "null::uuid" if v is None else f"'{v}'::uuid" if v in ids else repr(v) for v in row
            )
            + ")"
            for row in rows
        )

    shadows = (
        f"with t_balances (user_id, balance, held) as (values "
        f"{values([(u, *b) for u, b in balances.items()])}), "
        f"t_ledger (user_id, delta_balance, delta_held) as (values {values(ledger)}), "
        f"t_holds (user_id, amount, captured, status) as (values {values(holds)}), ledger as ("
    )
    sql = ledger_audit_repo._DRIFT
    for table, shadow in (
        ("public.credit_balances", "t_balances"),
        ("public.credit_ledger", "t_ledger"),
        ("public.credit_reservations", "t_holds"),
    ):
        assert sql.count(table) == 1, table
        sql = sql.replace(table, shadow)
    assert "with ledger as (" in sql
    monkeypatch.setattr(ledger_audit_repo, "_DRIFT", sql.replace("with ledger as (", shadows, 1))

    assert PgLedgerAuditRepo(backend_pool).balance_drift() == [
        Drift(wrong_balance, 11, 10, 0, 0),
        Drift(wrong_held, 10, 10, 2, 0),
        Drift(wrong_holds, 10, 10, 2, 2),
        Drift(no_row_ledger, 0, 7, 0, 0),
        Drift(no_row_hold, 0, 0, 0, 0),
    ]


def test_deleted_account_leaves_anonymised_rows_and_no_drift(
    make_user, auth_admin, backend_conn: Conn, backend_pool
) -> None:
    uid = make_user(confirmed=True).id
    grant(backend_conn, uid, 30, new_key("m5-anon"))
    sid = insert_session(backend_conn, uid)
    reserve(backend_conn, uid, sid, 5, new_key("m5-anon-r"))
    ids = [r["id"] for r in ledger_rows(backend_conn, uid)]

    assert auth_admin.delete(uid) is True

    sql = (
        "select count(*) from public.credit_ledger where id = any(%s::bigint[]) and user_id is null"
    )
    assert scalar(backend_conn, sql, (ids,)) == len(ids) == 2
    audit = PgLedgerAuditRepo(backend_pool)
    assert [d for d in audit.balance_drift() if d.user_id in (uid, None, "None")] == []


def test_stuck_hold_branches(user_a, backend_conn: Conn, backend_pool) -> None:
    uid, now = user_a.id, datetime.now(UTC)
    grant(backend_conn, uid, 100, new_key("m5-stuck"))
    cases: dict[str, tuple[str, str]] = {}  # label -> (reservation_id, session_id)

    def hold(label: str, status: str, age: timedelta) -> None:
        sid = insert_session_row(backend_conn, uid, status, updated_at=now - age)
        cases[label] = reserve(backend_conn, uid, sid, 1, new_key("m5-stuck-r")), sid

    for status in TERMINAL:
        hold(f"old {status}", status, timedelta(minutes=10))
        hold(f"new {status}", status, timedelta(minutes=1))
    for status in ACTIVE:
        hold(f"old {status}", status, timedelta(hours=2))
        hold(f"new {status}", status, timedelta(minutes=10))
    hold("paused", "awaiting_input", timedelta(days=3))
    hold("settled", "succeeded", timedelta(minutes=10))
    settle(backend_conn, cases["settled"][0], 1, new_key("m5-stuck-s"))
    hold("gone", "running", timedelta(0))
    backend_conn.execute("delete from public.cv_sessions where id = %s", (cases["gone"][1],))

    audit = PgLedgerAuditRepo(backend_pool)
    ours = {rid for rid, _ in cases.values()}
    found = {h.reservation_id: h for h in audit.stuck_holds() if h.reservation_id in ours}
    expected = {f"old {s}" for s in TERMINAL + ACTIVE}
    assert {label for label, (rid, _) in cases.items() if rid in found} == expected
    for label in expected:
        rid, sid = cases[label]
        assert found[rid] == StuckHold(rid, sid, label.split()[1])

    # A deleted session's hold is aged by the reservation, which cannot be backdated.
    rid = cases["gone"][0]
    assert StuckHold(rid, None, None) in audit.stuck_holds(older_than_s=0)
