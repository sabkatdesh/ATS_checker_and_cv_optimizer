"""Operational state shared by the API and the worker: switches and what has been spent."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol


@dataclass(frozen=True)
class FlagRow:
    enabled: bool
    rules: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class OpsSnapshot:
    flags: dict[str, FlagRow]
    day_usd: Decimal
    month_usd: Decimal


class OpsRepo(Protocol):
    def snapshot(self, day_start: datetime, month_start: datetime) -> OpsSnapshot: ...

    def set_flag(self, key: str, enabled: bool, rules: dict[str, Any]) -> None: ...
