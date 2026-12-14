"""In-memory TierUpgradeRepo on the fake sessions and ledger."""

import threading
from collections import defaultdict
from collections.abc import Callable

from app.domain.credits.errors import CreditsRejected
from app.domain.credits.pricing import DEFAULT_TIER
from app.ports.credits import TierUpgrade
from tests.fakes.memory_credit_ops import MemoryCreditOps
from tests.fakes.memory_session_repos import MemorySessionRepo


class MemoryTierUpgrade:
    """One lock per session stands in for the advisory lock; a refused charge changes nothing."""

    def __init__(self, sessions: MemorySessionRepo, credit_ops: MemoryCreditOps) -> None:
        self._sessions, self._credit_ops = sessions, credit_ops
        self._locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)

    def upgrade(
        self,
        user_id: str,
        session_id: str,
        to_tier: str,
        charge_for: Callable[[str | None], int],
        idem: str,
    ) -> TierUpgrade:
        with self._locks[session_id]:
            row = self._sessions.rows.get(session_id)
            if row is None or row["user_id"] != user_id:
                raise CreditsRejected("INVALID_SESSION")
            paid = row.get("paid_tier")
            amount = charge_for(paid)
            if amount <= 0:
                return TierUpgrade(paid, 0)
            self._credit_ops.tier_upgrade(
                user_id, session_id, paid or DEFAULT_TIER, to_tier, amount, idem
            )
            row["paid_tier"] = to_tier
            return TierUpgrade(to_tier, amount)
