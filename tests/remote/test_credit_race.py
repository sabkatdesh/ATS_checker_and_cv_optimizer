"""20 concurrent credits_reserve calls against a balance that covers 10 of them."""

import asyncio
from typing import Any

from psycopg import AsyncConnection, errors
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app.adapters.db.credit_ops_repo import RESERVE_SQL
from app.adapters.db.ledger_audit_repo import PgLedgerAuditRepo
from tests.remote._credit_helpers import reservations
from tests.remote._helpers import (
    APPLICATION_NAME,
    Conn,
    assert_invariant,
    grant,
    insert_session,
    new_key,
)

CALLERS = 20


def _race_dsn(dsn: str) -> str:
    """The session pooler caps clients at about 15 on the dev compute, so 20 separate
    connections go through the transaction pooler of the same project (port 6543). One
    autocommit statement per connection, unprepared, is safe there."""
    info = conninfo_to_dict(dsn)
    pooled = str(info.get("host", "")).endswith(".pooler.supabase.com")
    if pooled and str(info.get("port") or "5432") == "5432":
        return make_conninfo(dsn, port=6543)
    return dsn


async def _race(dsn: str, params: list[dict[str, Any]]) -> list[Any]:
    opened = await asyncio.gather(
        *(
            AsyncConnection.connect(
                dsn,
                autocommit=True,
                prepare_threshold=None,
                connect_timeout=20,
                application_name=APPLICATION_NAME,
            )
            for _ in params
        ),
        return_exceptions=True,
    )
    conns = [c for c in opened if isinstance(c, AsyncConnection)]
    try:
        failed = [type(e).__name__ for e in opened if isinstance(e, BaseException)]
        assert not failed, f"{len(failed)} of {len(params)} connections failed: {set(failed)}"

        async def reserve(conn: AsyncConnection, values: dict[str, Any]) -> str:
            cursor = await conn.execute(RESERVE_SQL, values)
            row = await cursor.fetchone()
            assert row is not None
            return str(row[0])

        return await asyncio.gather(
            *(reserve(c, p) for c, p in zip(conns, params, strict=True)), return_exceptions=True
        )
    finally:
        await asyncio.gather(*(c.close() for c in conns), return_exceptions=True)


def test_twenty_reserves_of_ten_against_a_hundred(
    user_a, backend_conn: Conn, backend_pool, dsn: str
) -> None:
    uid = user_a.id
    grant(backend_conn, uid, 100, new_key("m5-race-fund"))
    sid = insert_session(backend_conn, uid)
    params = [
        {"user_id": uid, "session_id": sid, "amount": 10, "idem": new_key(f"m5-race-{i}")}
        for i in range(CALLERS)
    ]

    # psycopg's async mode needs a selector loop (the Windows default is a proactor loop).
    results = asyncio.run(_race(_race_dsn(dsn), params), loop_factory=asyncio.SelectorEventLoop)

    won = [r for r in results if isinstance(r, str)]
    lost = [r for r in results if isinstance(r, errors.RaiseException)]
    assert (len(won), len(lost)) == (10, 10), [type(r).__name__ for r in results]
    assert all("INSUFFICIENT_CREDITS" in str(r) for r in lost)
    assert {r["id"] for r in reservations(backend_conn, uid)} == set(won)
    assert assert_invariant(backend_conn, uid) == (100, 100)
    audit = PgLedgerAuditRepo(backend_pool)
    ours = [d for d in audit.balance_drift() if d.user_id == uid]
    assert ours == []
