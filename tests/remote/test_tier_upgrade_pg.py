"""Template switches and concurrent tier upgrades, with temporary m5test-* templates."""

from collections.abc import Iterator
from functools import partial

import pytest

from app.domain.credits.errors import InsufficientCredits
from app.services.template_switch import SwitchResult, switch_template
from tests.remote._credit_helpers import (
    app_container,
    insert_session_row,
    ledger_rows,
    race_behind_lock,
    session_row,
    wide_pool,
)
from tests.remote._helpers import Conn, assert_invariant, grant, new_key

SESSION_LOCK_SEED = 1
DESIGNED, PREMIUM = "m5test-designed", "m5test-premium"


@pytest.fixture
def templates(backend_conn: Conn) -> Iterator[None]:
    """Fixed ids and an upsert, so a crashed run's rows are reused and then removed."""
    try:
        for template_id, tier in ((DESIGNED, "designed"), (PREMIUM, "premium")):
            backend_conn.execute(
                "insert into public.templates (id, name, tier, is_active) "
                "values (%s, 'm5test', %s, true) "
                "on conflict (id) do update set tier = excluded.tier, is_active = true",
                (template_id, tier),
            )
        yield
    finally:
        backend_conn.execute(
            "delete from public.templates where id = any(%s)", ([DESIGNED, PREMIUM],)
        )


def _finished(conn: Conn, uid: str) -> str:
    return insert_session_row(
        conn,
        uid,
        "succeeded",
        template_id="classic",
        paid_tier="standard",
        price_credits=8,
        tailored_cv={"full_name": "M5 Test"},
    )


def _upgrades(conn: Conn, uid: str) -> list[tuple[int, str, str, str]]:
    return [
        (r["delta_balance"], r["reason"], r["session_id"], r["idempotency_key"])
        for r in ledger_rows(conn, uid)
        if r["kind"] == "tier_upgrade"
    ]


def test_upgrade_charges_four_then_nothing(
    templates, user_a, backend_conn: Conn, backend_pool, remote_env
) -> None:
    uid = user_a.id
    grant(backend_conn, uid, 20, new_key("m5-tier"))
    sid = _finished(backend_conn, uid)
    c = app_container(backend_pool, remote_env)
    assert c.credits_service.priced_template(uid, PREMIUM, False, False)[1].total == 12

    first = switch_template(c, uid, sid, PREMIUM)
    assert first == SwitchResult(PREMIUM, "premium", 4, 16)
    second = switch_template(c, uid, sid, DESIGNED)
    assert second == SwitchResult(DESIGNED, "premium", 0, 16)
    assert switch_template(c, uid, sid, PREMIUM).charged == 0

    row = session_row(backend_conn, sid)
    assert row is not None and (row["paid_tier"], row["template_id"]) == ("premium", PREMIUM)
    assert row["current_render_id"] is not None
    key = f"upgrade:{sid}:premium"
    assert _upgrades(backend_conn, uid) == [(-4, "standard->premium", sid, key)]
    assert assert_invariant(backend_conn, uid) == (16, 0)


def test_upgrade_without_credits_changes_nothing(
    templates, user_a, backend_conn: Conn, backend_pool, remote_env
) -> None:
    uid = user_a.id
    grant(backend_conn, uid, 3, new_key("m5-tier-poor"))
    sid = _finished(backend_conn, uid)
    c = app_container(backend_pool, remote_env)

    with pytest.raises(InsufficientCredits) as exc:
        c.credits_service.upgrade(uid, sid, "premium")

    assert exc.value.required == 4
    row = session_row(backend_conn, sid)
    assert row is not None and row["paid_tier"] == "standard"
    assert _upgrades(backend_conn, uid) == []
    assert assert_invariant(backend_conn, uid) == (3, 0)


@pytest.mark.parametrize(
    ("order", "charges"),
    [
        (("premium", "designed"), [4, 0]),
        (("designed", "premium"), [2, 2]),
        (("premium", "premium"), [4, 0]),
    ],
    ids=["premium-first", "designed-first", "same-tier"],
)
def test_concurrent_upgrades_never_exceed_the_highest_tier(
    user_a, backend_conn: Conn, remote_env, order: tuple[str, str], charges: list[int]
) -> None:
    uid = user_a.id
    grant(backend_conn, uid, 20, new_key("m5-tier-race"))
    sid = _finished(backend_conn, uid)
    with wide_pool(remote_env) as pool:
        service = app_container(pool, remote_env).credits_service
        calls = [partial(service.upgrade, uid, sid, tier) for tier in order]
        results = race_behind_lock(backend_conn, sid, SESSION_LOCK_SEED, calls)

    assert [r.charged for r in results] == charges, results
    row = session_row(backend_conn, sid)
    assert row is not None and row["paid_tier"] == "premium"
    assert -sum(u[0] for u in _upgrades(backend_conn, uid)) == 4
    assert assert_invariant(backend_conn, uid) == (16, 0)
