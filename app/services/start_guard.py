"""Whether a new generation may start. Running work is never stopped by this."""

import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

import structlog

from app.config.ops_settings import OpsSettings
from app.observability.alerts import alert, alert_warning
from app.ports.clock import Clock
from app.ports.ops import OpsRepo, OpsSnapshot

_log = structlog.get_logger("guard")

CACHE_S = 15
AUTH_PAUSE_S = 600
Reason = Literal["ok", "switched_off", "llm_blocked", "daily_spend", "monthly_spend"]


@dataclass(frozen=True)
class StartVerdict:
    allowed: bool
    reason: Reason = "ok"
    retry_after_s: int | None = None


class StartGuard:
    def __init__(self, repo: OpsRepo, ops: OpsSettings, clock: Clock, timezone: str) -> None:
        self._repo, self._ops, self._clock = repo, ops, clock
        self._zone = ZoneInfo(timezone)
        self._lock = threading.Lock()
        self._cached: tuple[datetime, StartVerdict] | None = None

    def check(self) -> StartVerdict:
        with self._lock:
            now = self._clock.now()
            if self._cached and (now - self._cached[0]).total_seconds() < CACHE_S:
                return self._cached[1]
            try:
                verdict = self._read(now)
            except Exception as exc:  # a start needs the database anyway: do not add a failure
                _log.warning("guard.unreadable", error_type=type(exc).__name__)
                verdict = StartVerdict(True)
            self._cached = (now, verdict)
            return verdict

    def forget(self) -> None:
        """The switch was just changed: read it again on the next check."""
        with self._lock:
            self._cached = None

    def note_auth_denied(self) -> None:
        """The model refused our credentials, or a budget action blocked them."""
        alert("llm.auth_denied")
        until = self._clock.now() + timedelta(seconds=AUTH_PAUSE_S)
        try:
            self._repo.set_flag("llm_blocked", True, {"until": until.isoformat()})
        except Exception as exc:
            _log.warning("guard.unwritable", error_type=type(exc).__name__)
        with self._lock:
            self._cached = None

    def _read(self, now: datetime) -> StartVerdict:
        local = now.astimezone(self._zone)
        day = local.replace(hour=0, minute=0, second=0, microsecond=0)
        month = day.replace(day=1)
        found = self._repo.snapshot(day, month)
        self._alert_on_spend(found, day, month)
        switch = found.flags.get("generation")
        if switch and not switch.enabled:
            return StartVerdict(False, "switched_off")
        blocked = found.flags.get("llm_blocked")
        if blocked and blocked.enabled:
            left = datetime.fromisoformat(blocked.rules["until"]) - now
            if left > timedelta(0):
                return StartVerdict(False, "llm_blocked", int(left.total_seconds()))
        monthly = self._ops.monthly_llm_usd
        if monthly is not None and found.month_usd >= monthly:
            next_month = (month + timedelta(days=32)).replace(day=1)
            return StartVerdict(False, "monthly_spend", int((next_month - local).total_seconds()))
        if found.day_usd >= self._ops.daily_llm_usd:
            tomorrow = day + timedelta(days=1)
            return StartVerdict(False, "daily_spend", int((tomorrow - local).total_seconds()))
        return StartVerdict(True)

    def _alert_on_spend(self, found: OpsSnapshot, day: datetime, month: datetime) -> None:
        row = found.flags.get("spend_alerts")
        sent: list[str] = list(row.rules.get("sent", [])) if row else []
        due: list[tuple[str, str]] = []  # (period key, alert name)
        monthly = self._ops.monthly_llm_usd
        for percent in (50, 80, 100):
            if monthly and found.month_usd * 100 >= monthly * Decimal(percent):
                due.append((f"{month:%Y-%m}:{percent}", f"spend.month_{percent}"))
        if found.day_usd >= self._ops.daily_llm_usd:
            due.append((f"{day:%Y-%m-%d}:100", "spend.day_100"))
        new = [(key, name) for key, name in due if key not in sent]
        if not new:
            return
        for _, name in new:
            (alert if name.endswith("_100") else alert_warning)(name)
        keep = (sent + [key for key, _ in new])[-40:]
        self._repo.set_flag("spend_alerts", True, {"sent": keep})
