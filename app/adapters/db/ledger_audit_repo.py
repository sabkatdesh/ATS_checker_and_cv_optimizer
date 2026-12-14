"""Read-only ledger invariant queries. Maintenance across all users, so not user scoped."""

from typing import Any

from app.adapters.db.errors import map_db_errors
from app.domain.sessions.status import TERMINAL_STATUSES
from app.ports.credits import Drift, StuckHold

# A run that should be moving. awaiting_input is left out: a paused run holds for days.
_ACTIVE_STATUSES = ("draft", "queued", "running")
_ACTIVE_OLDER_THAN_S = 3600

# One statement, so all three sources are read from the same snapshot. Anonymised ledger rows
# (user_id null after an account purge) belong to nobody and are not drift.
_DRIFT = """
with ledger as (
    select user_id, sum(delta_balance) as balance, sum(delta_held) as held
    from public.credit_ledger where user_id is not null group by user_id
), open_holds as (
    select user_id, sum(amount - captured) as held
    from public.credit_reservations where status = 'held' group by user_id
)
select user_id::text as user_id,
       coalesce(b.balance, 0) as balance, coalesce(l.balance, 0) as ledger_balance,
       coalesce(b.held, 0) as held, coalesce(l.held, 0) as ledger_held
from public.credit_balances b
full join ledger l using (user_id)
full join open_holds o using (user_id)
where b.user_id is null
   or b.balance <> coalesce(l.balance, 0)
   or b.held <> coalesce(l.held, 0)
   or b.held <> coalesce(o.held, 0)
order by user_id
"""

# updated_at, not the reservation's age: a long run that has just ended is about to settle.
_STUCK = """
select r.id::text as reservation_id, r.session_id::text as session_id, s.status
from public.credit_reservations r
left join public.cv_sessions s on s.id = r.session_id
where r.status = 'held' and (
    (s.id is null and r.created_at < now() - make_interval(secs => %(older_than_s)s))
    or (s.status = any(%(terminal)s)
        and s.updated_at < now() - make_interval(secs => %(older_than_s)s))
    or (s.status = any(%(active)s)
        and s.updated_at < now() - make_interval(secs => %(active_older_than_s)s))
)
order by r.created_at
"""


class PgLedgerAuditRepo:
    def __init__(self, pool: Any) -> None:
        self._pool = pool

    def balance_drift(self) -> list[Drift]:
        with map_db_errors(), self._pool.connection() as conn:
            rows = conn.execute(_DRIFT).fetchall()
        return [
            Drift(
                r["user_id"],
                int(r["balance"]),
                int(r["ledger_balance"]),
                int(r["held"]),
                int(r["ledger_held"]),
            )
            for r in rows
        ]

    def stuck_holds(self, older_than_s: int = 300) -> list[StuckHold]:
        params = {
            "older_than_s": older_than_s,
            "active_older_than_s": _ACTIVE_OLDER_THAN_S,
            "terminal": sorted(TERMINAL_STATUSES),
            "active": list(_ACTIVE_STATUSES),
        }
        with map_db_errors(), self._pool.connection() as conn:
            rows = conn.execute(_STUCK, params).fetchall()
        return [StuckHold(r["reservation_id"], r["session_id"], r["status"]) for r in rows]
