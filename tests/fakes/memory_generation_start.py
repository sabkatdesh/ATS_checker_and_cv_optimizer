"""In-memory GenerationStartRepo on the fake sessions and ledger."""

import threading
from collections.abc import Callable
from datetime import UTC, datetime

from app.domain.credits.errors import DailyLimitReached
from app.ports.credits import NewSession
from tests.fakes.memory_credit_ops import MemoryCreditOps
from tests.fakes.memory_session_repos import MemorySessionRepo


class MemoryGenerationStart:
    """One lock stands in for the advisory lock; a refused reserve removes the session."""

    def __init__(self, sessions: MemorySessionRepo, credit_ops: MemoryCreditOps) -> None:
        self._sessions, self._credit_ops = sessions, credit_ops
        self._lock = threading.Lock()
        self.clock: Callable[[], datetime] = lambda: datetime.now(UTC)

    def count_today(self, user_id: str, day_start_utc: datetime) -> int:
        return sum(
            r["user_id"] == user_id and r["status"] != "failed" and r["created_at"] >= day_start_utc
            for r in self._sessions.rows.values()
        )

    def start(
        self,
        new: NewSession,
        amount: int,
        idem: str,
        daily_cap: int | None,
        day_start_utc: datetime,
    ) -> str:
        with self._lock:
            if daily_cap is not None and self.count_today(new.user_id, day_start_utc) >= daily_cap:
                raise DailyLimitReached(daily_cap, 0)
            self._sessions.create(
                new.user_id,
                new.session_id,
                jd_text=new.jd_text,
                source_cv=new.source_cv,
                options=new.options,
                template_id=new.template_id,
            )
            self._sessions.rows[new.session_id].update(
                paid_tier=new.paid_tier,
                price_credits=new.price_credits,
                created_at=self.clock(),
            )
            try:
                return self._credit_ops.reserve(new.user_id, new.session_id, amount, idem)
            except BaseException:
                del self._sessions.rows[new.session_id]
                raise
