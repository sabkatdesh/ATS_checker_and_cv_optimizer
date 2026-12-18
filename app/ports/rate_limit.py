from dataclasses import dataclass
from typing import Protocol


class LimiterUnavailable(Exception):  # noqa: N818 - the name is part of the port contract
    """The rate-limit backend cannot be reached (connection error or timeout)."""


@dataclass(frozen=True)
class RateDecision:
    allowed: bool
    retry_after_s: int  # 0 when allowed


class RateLimiter(Protocol):
    async def hit(self, bucket: str, limit: int, window_s: int) -> RateDecision:
        """Count one hit in a fixed window. Raises LimiterUnavailable."""
        ...
