"""Ports for credit operations. Balances change only through the SQL functions."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.ports.repositories import JsonDict


@dataclass(frozen=True)
class ReservationRow:
    id: str
    amount: int
    captured: int
    status: str


@dataclass(frozen=True)
class NewSession:
    """The cv_sessions row a priced start inserts."""

    user_id: str
    session_id: str
    jd_text: str
    source_cv: JsonDict
    options: JsonDict
    template_id: str
    paid_tier: str
    price_credits: int


class GenerationStartRepo(Protocol):
    def start(
        self,
        new: NewSession,
        amount: int,
        idem: str,
        daily_cap: int | None,
        day_start_utc: datetime,
    ) -> str:
        """Insert the session and reserve `amount` in one transaction; returns the
        reservation id. With a `daily_cap`, concurrent starts of one user are serialised
        and count_today() must be below it. Raises DailyLimitReached (retry_after_s is 0:
        the caller owns the clock and the time zone) or the errors of
        CreditOpsRepo.reserve; either way nothing is stored."""
        ...

    def count_today(self, user_id: str, day_start_utc: datetime) -> int:
        """The user's sessions created since `day_start_utc`; failed ones do not count."""
        ...


class CreditOpsRepo(Protocol):
    """Rejections raise app.domain.credits.errors: InsufficientCredits, AlreadySettled or
    CreditsRejected."""

    def reserve(self, user_id: str, session_id: str, amount: int, idem: str) -> str:
        """Hold `amount`; returns the reservation id. A replayed key returns the same id."""
        ...

    def settle(self, reservation_id: str, capture: int, idem: str) -> None:
        """Keep `capture` and release the rest. A replay with the same key is a no-op."""
        ...

    def tier_upgrade(
        self, user_id: str, session_id: str, from_tier: str, to_tier: str, amount: int, idem: str
    ) -> int:
        """Charge the difference once per key; returns the balance."""
        ...

    def open_reservation(self, user_id: str, session_id: str) -> ReservationRow | None:
        """The newest reservation of this user's session, whatever its status."""
        ...

    def ledger_page(
        self, user_id: str, before: tuple[datetime, int] | None, limit: int
    ) -> list[JsonDict]:
        """Newest first by (created_at, id); only rows strictly older than `before`."""
        ...
