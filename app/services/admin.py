"""The owner page: what was spent, the pause switch and held bonuses."""

from collections.abc import Iterable
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from app.ports.admin import AdminRepo


def _total(rows: Iterable[dict[str, Any]]) -> Decimal:
    return sum((Decimal(r["cost_usd"] or 0) for r in rows), Decimal(0))


def _by(rows: list[dict[str, Any]], key: str, values: list[str]) -> list[dict[str, Any]]:
    out = []
    for value in sorted(set(values)):
        group = [r for r, v in zip(rows, values, strict=True) if v == value]
        out.append({key: value, "calls": len(group), "cost_usd": str(_total(group))})
    return out


def costs(repo: AdminRepo, now: datetime, days: int, day_zone: str) -> dict[str, Any]:
    rows = repo.calls_since(now - timedelta(days=days))
    zone = ZoneInfo(day_zone)
    sessions = {r["session_id"] for r in rows if r["session_id"]}
    of_sessions = _total(r for r in rows if r["session_id"])
    per_cv = str((of_sessions / len(sessions)).quantize(Decimal("0.01"))) if sessions else None
    return {
        "total_usd": str(_total(rows)),
        "per_cv_usd": per_cv,
        "days": _by(rows, "day", [r["at"].astimezone(zone).date().isoformat() for r in rows]),
        "steps": _by(rows, "step", [str(r["step"]) for r in rows]),
        "calls": len(rows),
        "fallback_calls": sum(1 for r in rows if r["fallback_used"]),
    }


def approve(repo: AdminRepo, user_ids: list[str], amount: int) -> int:
    return sum(repo.approve_bonus(user_id, amount) for user_id in dict.fromkeys(user_ids))
