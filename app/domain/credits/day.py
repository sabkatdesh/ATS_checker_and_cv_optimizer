"""The daily-cap day: it starts and resets at local midnight."""

import math
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, tzinfo


@dataclass(frozen=True)
class DayWindow:
    start_utc: datetime
    seconds_left: int  # until the next local midnight, at least 1


def day_window(now: datetime, zone: tzinfo) -> DayWindow:
    """`now` must be timezone-aware."""
    today = now.astimezone(zone).date()
    start = datetime.combine(today, time(), zone).astimezone(UTC)
    reset = datetime.combine(today + timedelta(days=1), time(), zone).astimezone(UTC)
    return DayWindow(start, max(1, math.ceil((reset - now).total_seconds())))
