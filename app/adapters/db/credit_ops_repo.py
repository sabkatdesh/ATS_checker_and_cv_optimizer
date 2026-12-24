"""Reserve, settle and upgrade through the SQL functions, plus reservation and ledger reads."""

from datetime import datetime
from typing import Any

from app.adapters.db.credit_errors import map_credit_errors
from app.adapters.db.errors import map_db_errors
from app.ports.credits import ReservationRow
from app.ports.repositories import JsonDict, is_uuid

RESERVE_SQL = (
    "select public.credits_reserve(%(user_id)s, %(session_id)s, %(amount)s, %(idem)s)::text as id"
)
_SETTLE = "select public.credits_settle(%(reservation_id)s, %(capture)s, %(idem)s)"
TIER_UPGRADE_SQL = (
    "select public.credits_tier_upgrade(%(user_id)s, %(session_id)s, %(from_tier)s, "
    "%(to_tier)s, %(amount)s, %(idem)s) as balance"
)
_OPEN_RESERVATION = (
    "select id::text as id, amount, captured, status from public.credit_reservations "
    "where user_id = %(user_id)s and session_id = %(session_id)s "
    "order by created_at desc, id desc limit 1"
)
_RESERVATION = (
    "select id::text as id, amount, captured, status from public.credit_reservations "
    "where user_id = %(user_id)s and id = %(reservation_id)s"
)
_PAGE = (
    "select id, kind, delta_balance, delta_held, reason, session_id::text as session_id, "
    "created_at from public.credit_ledger where user_id = %(user_id)s "
)
_PAGE_ORDER = "order by created_at desc, id desc limit %(limit)s"
_FIRST_PAGE = _PAGE + _PAGE_ORDER
_NEXT_PAGE = _PAGE + "and (created_at, id) < (%(before_at)s, %(before_id)s) " + _PAGE_ORDER


class PgCreditOpsRepo:
    def __init__(self, pool: Any) -> None:
        self._pool = pool

    def reserve(self, user_id: str, session_id: str, amount: int, idem: str) -> str:
        params = {"user_id": user_id, "session_id": session_id, "amount": amount, "idem": idem}
        with map_credit_errors(required=amount), self._pool.connection() as conn:
            row = conn.execute(RESERVE_SQL, params).fetchone()
        return str(row["id"])

    def settle(self, reservation_id: str, capture: int, idem: str) -> None:
        params = {"reservation_id": reservation_id, "capture": capture, "idem": idem}
        with map_credit_errors(settling=True), self._pool.connection() as conn:
            conn.execute(_SETTLE, params)

    def tier_upgrade(
        self, user_id: str, session_id: str, from_tier: str, to_tier: str, amount: int, idem: str
    ) -> int:
        params = {
            "user_id": user_id,
            "session_id": session_id,
            "from_tier": from_tier,
            "to_tier": to_tier,
            "amount": amount,
            "idem": idem,
        }
        with map_credit_errors(required=amount), self._pool.connection() as conn:
            row = conn.execute(TIER_UPGRADE_SQL, params).fetchone()
        return int(row["balance"])

    def open_reservation(self, user_id: str, session_id: str) -> ReservationRow | None:
        if not (is_uuid(user_id) and is_uuid(session_id)):
            return None
        return self._one(_OPEN_RESERVATION, {"user_id": user_id, "session_id": session_id})

    def reservation(self, user_id: str, reservation_id: str) -> ReservationRow | None:
        if not (is_uuid(user_id) and is_uuid(reservation_id)):
            return None
        return self._one(_RESERVATION, {"user_id": user_id, "reservation_id": reservation_id})

    def _one(self, sql: str, params: dict[str, str]) -> ReservationRow | None:
        with map_db_errors(), self._pool.connection() as conn:
            row = conn.execute(sql, params).fetchone()
        if row is None:
            return None
        return ReservationRow(row["id"], int(row["amount"]), int(row["captured"]), row["status"])

    def ledger_page(
        self, user_id: str, before: tuple[datetime, int] | None, limit: int
    ) -> list[JsonDict]:
        sql, params = _FIRST_PAGE, {"user_id": user_id, "limit": limit}
        if before is not None:
            sql = _NEXT_PAGE
            params |= {"before_at": before[0], "before_id": before[1]}
        with map_db_errors(), self._pool.connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]
