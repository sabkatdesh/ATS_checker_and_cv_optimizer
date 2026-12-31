"""Queries for the daily upkeep. Maintenance across all users, so not user scoped."""

from collections.abc import Callable
from datetime import datetime
from typing import Any

from psycopg_pool import ConnectionPool

from app.adapters.db.errors import map_db_errors

_STALE = """
select r.id, r.pdf_path, r.thumbnail_path, r.pages
from public.renders r
join public.profiles p on p.user_id = r.user_id
where p.never_paid
  and r.created_at < %(before)s
  and not exists (select 1 from public.cv_sessions s
                   where s.user_id = r.user_id and s.updated_at >= %(before)s)
  and not exists (select 1 from public.jobs j
                   where j.user_id = r.user_id and j.created_at >= %(before)s)
order by r.created_at
limit %(limit)s
"""


class PgRetentionRepo:
    def __init__(self, pool: Callable[[], ConnectionPool]) -> None:
        self._pool = pool

    def _all(self, sql: str, params: dict[str, Any]) -> list[Any]:
        with map_db_errors(), self._pool().connection() as conn:
            return conn.execute(sql, params).fetchall()

    def _run(self, sql: str, params: dict[str, Any]) -> int:
        with map_db_errors(), self._pool().connection() as conn:
            return conn.execute(sql, params).rowcount

    def stale_free_renders(self, inactive_since: datetime, limit: int) -> list[dict[str, Any]]:
        return self._all(_STALE, {"before": inactive_since, "limit": limit})

    def delete_render(self, render_id: str) -> None:
        self._run("delete from public.renders where id = %(id)s", {"id": render_id})

    def delete_llm_calls(self, before: datetime) -> int:
        sql = "delete from public.llm_calls where created_at < %(before)s"
        return self._run(sql, {"before": before})

    def delete_signup_guards(self, before: datetime) -> int:
        # 1970-01-01 marks the lifetime count: one signup bonus per device.
        sql = (
            "delete from public.signup_guards "
            "where day < %(before)s::date and day <> date '1970-01-01'"
        )
        return self._run(sql, {"before": before})

    def database_bytes(self) -> int:
        return int(self._all("select pg_database_size(current_database()) as n", {})[0]["n"])

    def storage_bytes(self) -> int:
        return int(self._all("select public.storage_bytes() as n", {})[0]["n"])
