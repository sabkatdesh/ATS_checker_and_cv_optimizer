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
