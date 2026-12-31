"""What the owner page reads and changes, across all users."""

from datetime import datetime
from typing import Any, Protocol


class AdminRepo(Protocol):
    def calls_since(self, since: datetime) -> list[dict[str, Any]]:
        """at, step, session_id, cost_usd, fallback_used of each model call."""
        ...

    def session_calls(self, session_id: str) -> list[dict[str, Any]]: ...

    def held_bonuses(self, limit: int) -> list[dict[str, Any]]: ...

    def approve_bonus(self, user_id: str, amount: int) -> bool:
        """True when it was held and is now granted."""
        ...
