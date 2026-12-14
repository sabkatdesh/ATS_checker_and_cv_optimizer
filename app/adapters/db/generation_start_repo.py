"""One transaction for a priced start: user lock, daily count, session insert, reserve."""

from datetime import datetime
from typing import Any

from app.adapters.db.credit_errors import map_credit_errors
from app.adapters.db.credit_ops_repo import RESERVE_SQL
from app.adapters.db.errors import map_db_errors
from app.adapters.db.session_repo import insert_session
from app.domain.credits.errors import DailyLimitReached
from app.ports.credits import NewSession

# Held until the transaction ends, so two starts of one user cannot both pass the count.
_USER_LOCK = "select pg_advisory_xact_lock(hashtextextended(%(user_id)s::text, 0))"
_COUNT_TODAY = (
    "select count(*) as n from public.cv_sessions where user_id = %(user_id)s "
    "and created_at >= %(day_start_utc)s and status <> 'failed'"
)


def _count(conn: Any, user_id: str, day_start_utc: datetime) -> int:
    params = {"user_id": user_id, "day_start_utc": day_start_utc}
    return int(conn.execute(_COUNT_TODAY, params).fetchone()["n"])


class PgGenerationStartRepo:
    def __init__(self, pool: Any) -> None:
        self._pool = pool

    def start(
        self,
        new: NewSession,
        amount: int,
        idem: str,
        daily_cap: int | None,
        day_start_utc: datetime,
    ) -> str:
        reserve = {
            "user_id": new.user_id,
            "session_id": new.session_id,
            "amount": amount,
            "idem": idem,
        }
        with (
            map_credit_errors(required=amount),
            self._pool.connection() as conn,
            conn.transaction(),
        ):
            if daily_cap is not None:
                conn.execute(_USER_LOCK, {"user_id": new.user_id})
                if _count(conn, new.user_id, day_start_utc) >= daily_cap:
                    raise DailyLimitReached(daily_cap, 0)
            insert_session(
                conn,
                new.user_id,
                new.session_id,
                jd_text=new.jd_text,
                source_cv=new.source_cv,
                options=new.options,
                template_id=new.template_id,
                paid_tier=new.paid_tier,
                price_credits=new.price_credits,
            )
            row = conn.execute(RESERVE_SQL, reserve).fetchone()
        return str(row["id"])

    def count_today(self, user_id: str, day_start_utc: datetime) -> int:
        with map_db_errors(), self._pool.connection() as conn:
            return _count(conn, user_id, day_start_utc)
