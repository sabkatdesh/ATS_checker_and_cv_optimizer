"""Owner queries. They are across all users, so only the admin routes may use them."""

from collections.abc import Callable
from datetime import datetime
from typing import Any

from psycopg_pool import ConnectionPool

from app.adapters.db.errors import map_db_errors

_CALLS = (
    "select created_at as at, step, session_id::text as session_id, cost_usd, fallback_used "
    "from public.llm_calls where created_at >= %(since)s order by created_at desc limit 50000"
)
_SESSION = (
    "select created_at as at, step, model, status, latency_ms, cost_usd, fallback_used "
    "from public.llm_calls where session_id = %(id)s::uuid order by created_at limit 200"
)
_HELD = (
    "select user_id::text as user_id, display_name, bonus_review_at from public.profiles "
    "where bonus_review_at is not null and bonus_granted_at is null "
    "order by bonus_review_at limit %(limit)s"
)
# One statement: the row is claimed and the credits are granted together. The ledger key is the
# one the normal claim uses, so nobody can get the bonus twice.
_APPROVE = """
with held as (
    update public.profiles set bonus_granted_at = now()
    where user_id = %(user_id)s::uuid
      and bonus_review_at is not null and bonus_granted_at is null
    returning user_id
)
select public.credits_grant(user_id, %(amount)s, 'signup_bonus', 'signup_bonus:' || user_id::text)
from held
"""


class PgAdminRepo:
    def __init__(self, pool: Callable[[], ConnectionPool]) -> None:
        self._pool = pool

    def _all(self, sql: str, params: dict[str, Any]) -> list[Any]:
        with map_db_errors(), self._pool().connection() as conn:
            return conn.execute(sql, params).fetchall()

    def calls_since(self, since: datetime) -> list[dict[str, Any]]:
        return self._all(_CALLS, {"since": since})

    def session_calls(self, session_id: str) -> list[dict[str, Any]]:
        return self._all(_SESSION, {"id": session_id})

    def held_bonuses(self, limit: int) -> list[dict[str, Any]]:
        return self._all(_HELD, {"limit": limit})

    def approve_bonus(self, user_id: str, amount: int) -> bool:
        return bool(self._all(_APPROVE, {"user_id": user_id, "amount": amount}))


class MemoryAdminRepo:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.held: list[str] = []
        self.granted: list[tuple[str, int]] = []

    def calls_since(self, since: datetime) -> list[dict[str, Any]]:
        return [c for c in self.calls if c["at"] >= since]

    def session_calls(self, session_id: str) -> list[dict[str, Any]]:
        return [c for c in self.calls if c["session_id"] == session_id]

    def held_bonuses(self, limit: int) -> list[dict[str, Any]]:
        rows = [{"user_id": u, "display_name": None, "bonus_review_at": None} for u in self.held]
        return rows[:limit]

    def approve_bonus(self, user_id: str, amount: int) -> bool:
        if user_id not in self.held:
            return False
        self.held.remove(user_id)
        self.granted.append((user_id, amount))
        return True
