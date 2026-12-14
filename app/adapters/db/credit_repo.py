"""Credit reads plus credits_grant(). Balances change only through the SQL functions."""

from typing import Any

from app.adapters.db.credit_errors import map_credit_errors
from app.adapters.db.errors import map_db_errors
from app.domain.credits.errors import CreditsRejected
from app.ports.repositories import JsonDict

_BALANCE = "select balance, held from public.credit_balances where user_id = %(user_id)s"
_LEDGER = (
    "select id, kind, delta_balance, delta_held, reason, session_id::text as session_id, "
    "created_at from public.credit_ledger where user_id = %(user_id)s "
    "order by created_at desc, id desc limit %(limit)s"
)
GRANT_SQL = "select public.credits_grant(%(user_id)s, %(amount)s, %(kind)s, %(idem)s) as balance"


class PgCreditRepo:
    def __init__(self, pool: Any) -> None:
        self._pool = pool

    def balance(self, user_id: str) -> tuple[int, int]:
        with map_db_errors(), self._pool.connection() as conn:
            row = conn.execute(_BALANCE, {"user_id": user_id}).fetchone()
        return (int(row["balance"]), int(row["held"])) if row else (0, 0)

    def ledger(self, user_id: str, limit: int = 50) -> list[JsonDict]:
        with map_db_errors(), self._pool.connection() as conn:
            rows = conn.execute(_LEDGER, {"user_id": user_id, "limit": limit}).fetchall()
        return [dict(r) for r in rows]

    def grant(self, user_id: str, amount: int, kind: str, idem: str) -> int:
        """Function rejections (bad key/kind/amount, key replayed by someone else) -> ValueError."""
        params = {"user_id": user_id, "amount": amount, "kind": kind, "idem": idem}
        try:
            with map_credit_errors(), self._pool.connection() as conn:
                row = conn.execute(GRANT_SQL, params).fetchone()
        except CreditsRejected as exc:
            raise ValueError(f"credits_grant rejected: {exc.code}") from None
        return int(row["balance"]) if row else 0
