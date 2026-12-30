"""Account state and data export. Every read for a person filters on their user id."""

from collections.abc import Callable
from datetime import datetime
from typing import Any

from psycopg_pool import ConnectionPool

from app.adapters.db.errors import map_db_errors
from app.adapters.db.one_shot import autocommit
from app.domain.jobs.status import CAP_COUNTED
from app.domain.terms import TERMS_VERSION
from app.ports.account import AccountRow, ExportRow

_EXPORT = {
    "profile": (
        "select display_name, locale, preferences, terms_version, terms_accepted_at, created_at "
        "from public.profiles where user_id = %(user_id)s"
    ),
    "cv_data": (
        "select cv_data, is_default from public.master_profiles where user_id = %(user_id)s"
    ),
    "sessions": (
        "select id, status, jd_text, source_cv, evidence, template_id, tailored_cv, "
        "cover_letter_text, created_at "
        "from public.cv_sessions where user_id = %(user_id)s order by created_at"
    ),
    "photos": (
        "select storage_path, created_at from public.photos "
        "where user_id = %(user_id)s order by created_at"
    ),
    "credits": (
        "select kind, delta_balance, delta_held, created_at "
        "from public.credit_ledger where user_id = %(user_id)s order by id"
    ),
    "renders": (
        "select session_id, pdf_path, created_at from public.renders "
        "where user_id = %(user_id)s and pdf_path is not null order by created_at desc"
    ),
}


class PgAccountRepo:
    def __init__(self, pool: Callable[[], ConnectionPool]) -> None:
        self._pool = pool

    def _all(self, sql: str, params: dict[str, Any]) -> list[Any]:
        with map_db_errors(), self._pool().connection() as conn:
            return conn.execute(sql, params).fetchall()

    def _run(self, sql: str, params: dict[str, Any]) -> None:
        with map_db_errors(), self._pool().connection() as conn:
            conn.execute(sql, params)

    def get(self, user_id: str) -> AccountRow:
        sql = "select terms_version, delete_after from public.profiles where user_id = %(user_id)s"
        with map_db_errors(), autocommit(self._pool()) as conn:  # one round trip
            rows = conn.execute(sql, {"user_id": user_id}).fetchall()
        if not rows:
            return AccountRow()
        return AccountRow(rows[0]["terms_version"], rows[0]["delete_after"])

    def accept_terms(self, user_id: str, version: str, at: datetime) -> None:
        self._run(
            "update public.profiles set terms_version = %(version)s, "
            "terms_accepted_at = %(at)s where user_id = %(user_id)s",
            {"user_id": user_id, "version": version, "at": at},
        )

    def set_deletion(self, user_id: str, delete_after: datetime | None) -> None:
        self._run(
            "update public.profiles set delete_after = %(after)s where user_id = %(user_id)s",
            {"user_id": user_id, "after": delete_after},
        )

    def due_for_deletion(self, now: datetime, limit: int) -> list[str]:
        rows = self._all(
            "select user_id::text as user_id from public.profiles "
            "where delete_after <= %(now)s order by delete_after limit %(limit)s",
            {"now": now, "limit": limit},
        )
        return [r["user_id"] for r in rows]

    def has_active_job(self, user_id: str) -> bool:
        sql = (
            "select 1 from public.jobs where user_id = %(user_id)s "
            "and status = any(%(active)s) limit 1"
        )
        return bool(self._all(sql, {"user_id": user_id, "active": sorted(CAP_COUNTED)}))

    def export_data(self, user_id: str) -> dict[str, list[dict[str, Any]]]:
        return {name: self._all(sql, {"user_id": user_id}) for name, sql in _EXPORT.items()}

    def record_export(self, export: ExportRow, at: datetime) -> None:
        self._run(
            "insert into public.data_exports (id, user_id, path, created_at) "
            "values (%(id)s, %(user_id)s, %(path)s, %(at)s)",
            {"id": export.id, "user_id": export.user_id, "path": export.path, "at": at},
        )

    def exports_since(self, user_id: str, since: datetime) -> int:
        sql = (
            "select count(*) as n from public.data_exports "
            "where user_id = %(user_id)s and created_at >= %(since)s"
        )
        return int(self._all(sql, {"user_id": user_id, "since": since})[0]["n"])

    def old_exports(self, before: datetime, limit: int) -> list[ExportRow]:
        rows = self._all(
            "select id::text as id, user_id::text as user_id, path from public.data_exports "
            "where created_at < %(before)s order by created_at limit %(limit)s",
            {"before": before, "limit": limit},
        )
        return [ExportRow(r["id"], r["user_id"], r["path"]) for r in rows]

    def delete_export(self, export_id: str) -> None:
        self._run("delete from public.data_exports where id = %(id)s", {"id": export_id})


class MemoryAccountRepo:
    """For tests and local runs. A person it has not seen has accepted the current terms."""

    def __init__(self) -> None:
        self.rows: dict[str, AccountRow] = {}
        self.data: dict[str, dict[str, list[dict[str, Any]]]] = {}
        self.active: set[str] = set()
        self.exports: list[tuple[ExportRow, datetime]] = []

    def get(self, user_id: str) -> AccountRow:
        return self.rows.get(user_id, AccountRow(TERMS_VERSION))

    def accept_terms(self, user_id: str, version: str, at: datetime) -> None:
        self.rows[user_id] = AccountRow(version, self.get(user_id).delete_after)

    def set_deletion(self, user_id: str, delete_after: datetime | None) -> None:
        self.rows[user_id] = AccountRow(self.get(user_id).terms_version, delete_after)

    def due_for_deletion(self, now: datetime, limit: int) -> list[str]:
        due = [u for u, r in self.rows.items() if r.delete_after and r.delete_after <= now]
        return due[:limit]

    def has_active_job(self, user_id: str) -> bool:
        return user_id in self.active

    def export_data(self, user_id: str) -> dict[str, list[dict[str, Any]]]:
        return self.data.get(user_id, {name: [] for name in _EXPORT})

    def record_export(self, export: ExportRow, at: datetime) -> None:
        self.exports.append((export, at))

    def exports_since(self, user_id: str, since: datetime) -> int:
        return sum(1 for e, at in self.exports if e.user_id == user_id and at >= since)

    def old_exports(self, before: datetime, limit: int) -> list[ExportRow]:
        return [e for e, at in self.exports if at < before][:limit]

    def delete_export(self, export_id: str) -> None:
        self.exports = [(e, at) for e, at in self.exports if e.id != export_id]
