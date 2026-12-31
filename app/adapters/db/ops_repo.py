"""Feature flags and spend, read in one round trip because every start asks for them."""

from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from typing import Any

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from app.ports.ops import FlagRow, OpsSnapshot

_SNAPSHOT = """
select
  (select coalesce(jsonb_object_agg(key, jsonb_build_object('enabled', enabled, 'rules', rules)),
                   '{}'::jsonb)
     from public.feature_flags
    where key in ('generation', 'llm_blocked', 'spend_alerts')) as flags,
  coalesce(sum(cost_usd) filter (where created_at >= %(day)s), 0) as day_usd,
  coalesce(sum(cost_usd), 0) as month_usd
from public.llm_calls
where created_at >= %(month)s
"""
_SET = """
insert into public.feature_flags (key, enabled, rules) values (%(key)s, %(enabled)s, %(rules)s)
on conflict (key) do update set enabled = excluded.enabled, rules = excluded.rules
"""


class PgOpsRepo:
    def __init__(self, pool: Callable[[], ConnectionPool]) -> None:
        self._pool = pool

    def snapshot(self, day_start: datetime, month_start: datetime) -> OpsSnapshot:
        with self._pool().connection() as conn:
            row: Any = conn.execute(_SNAPSHOT, {"day": day_start, "month": month_start}).fetchone()
        flags = {k: FlagRow(v["enabled"], v["rules"]) for k, v in row["flags"].items()}
        return OpsSnapshot(flags, Decimal(row["day_usd"]), Decimal(row["month_usd"]))

    def set_flag(self, key: str, enabled: bool, rules: dict[str, Any]) -> None:
        with self._pool().connection() as conn:
            conn.execute(_SET, {"key": key, "enabled": enabled, "rules": Jsonb(rules)})


class MemoryOpsRepo:
    """For tests and local runs without a database."""

    def __init__(self) -> None:
        self.flags: dict[str, FlagRow] = {}
        self._spend: list[tuple[datetime, Decimal]] = []

    def add_spend(self, at: datetime, usd: Decimal) -> None:
        self._spend.append((at, usd))

    def snapshot(self, day_start: datetime, month_start: datetime) -> OpsSnapshot:
        def since(start: datetime) -> Decimal:
            return sum((usd for at, usd in self._spend if at >= start), Decimal(0))

        return OpsSnapshot(dict(self.flags), since(day_start), since(month_start))

    def set_flag(self, key: str, enabled: bool, rules: dict[str, Any]) -> None:
        self.flags[key] = FlagRow(enabled, rules)
