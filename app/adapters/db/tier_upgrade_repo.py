"""One transaction for a tier upgrade: session lock, re-read the paid tier, charge, raise it."""

from collections.abc import Callable
from typing import Any

from app.adapters.db.credit_errors import map_credit_errors
from app.adapters.db.credit_ops_repo import TIER_UPGRADE_SQL
from app.adapters.db.errors import map_db_errors
from app.domain.credits.errors import CreditsRejected
from app.domain.credits.pricing import DEFAULT_TIER
from app.ports.credits import TierUpgrade

# Held until the transaction ends, so two upgrades of one session cannot both charge from
# the same paid tier.
_SESSION_LOCK = "select pg_advisory_xact_lock(hashtextextended(%(session_id)s::text, 1))"
_PAID_TIER = (
    "select paid_tier from public.cv_sessions where user_id = %(user_id)s and id = %(session_id)s"
)
_RAISE_TIER = (
    "update public.cv_sessions set paid_tier = %(to_tier)s "
    "where user_id = %(user_id)s and id = %(session_id)s"
)


class PgTierUpgradeRepo:
    def __init__(self, pool: Any) -> None:
        self._pool = pool

    def upgrade(
        self,
        user_id: str,
        session_id: str,
        to_tier: str,
        charge_for: Callable[[str | None], int],
        idem: str,
    ) -> TierUpgrade:
        session = {"user_id": user_id, "session_id": session_id}
        with map_db_errors(), self._pool.connection() as conn, conn.transaction():
            conn.execute(_SESSION_LOCK, {"session_id": session_id})
            row = conn.execute(_PAID_TIER, session).fetchone()
            if row is None:
                raise CreditsRejected("INVALID_SESSION")
            paid = row["paid_tier"]
            amount = charge_for(paid)
            if amount <= 0:
                return TierUpgrade(paid, 0)
            charge = session | {
                "from_tier": paid or DEFAULT_TIER,
                "to_tier": to_tier,
                "amount": amount,
                "idem": idem,
            }
            with map_credit_errors(required=amount):
                conn.execute(TIER_UPGRADE_SQL, charge)
            conn.execute(_RAISE_TIER, session | {"to_tier": to_tier})
        return TierUpgrade(to_tier, amount)
