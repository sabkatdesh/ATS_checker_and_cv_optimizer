"""renders rows. content_hash is globally unique; callers salt it per session and kind,
so a reused row is always the same user's row for the same session."""

from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from app.adapters.db.errors import DbConflict, map_db_errors

_EXISTING = (
    "select id::text as id from public.renders "
    "where content_hash = %(content_hash)s and user_id = %(user_id)s "
    "and session_id = %(session_id)s"
)
# The second select sees the statement's starting snapshot, so it only finds an older row.
_ADD = (
    "with ins as ("
    "insert into public.renders (session_id, user_id, pdf_path, content_hash, template_id) "
    "values (%(session_id)s, %(user_id)s, %(pdf_path)s, %(content_hash)s, %(template_id)s) "
    "on conflict (content_hash) do nothing returning id) "
    "select id::text as id from ins "
    "union all "
    "select id::text as id from public.renders "
    "where content_hash = %(content_hash)s and user_id = %(user_id)s "
    "and session_id = %(session_id)s "
    "limit 1"
)

_COLUMNS = (
    "id::text as id, content_hash, template_id, template_version, pdf_path, pages, "
    "thumbnail_path, page_count, render_ms, warnings"
)
_FIND = (
    f"select {_COLUMNS} from public.renders "  # noqa: S608
    "where content_hash = %(content_hash)s and user_id = %(user_id)s "
    "and session_id = %(session_id)s"
)
_ADD_RENDER = (
    "insert into public.renders (session_id, user_id, content_hash, template_id, "
    "template_version, pdf_path, pages, thumbnail_path, page_count, render_ms, warnings) "
    "values (%(session_id)s, %(user_id)s, %(content_hash)s, %(template_id)s, "
    "%(template_version)s, %(pdf_path)s, %(pages)s, %(thumbnail_path)s, %(page_count)s, "
    "%(render_ms)s, %(warnings)s) on conflict (content_hash) do nothing"
)


# content-addressed rows only (they have a thumbnail): their files are shared with no other row
_PRUNABLE = (
    "with ranked as (select id, user_id, session_id, pdf_path, pages, thumbnail_path, "
    "created_at, row_number() over (partition by session_id order by created_at desc, id desc) "
    "as n from public.renders "
    "where template_id <> 'cover_letter' and thumbnail_path is not null) "
    "select x.id::text as id, x.pdf_path, x.pages, x.thumbnail_path from ranked x "
    "join public.cv_sessions s on s.id = x.session_id "
    "where x.n > %(keep)s and x.created_at < %(before)s "
    "and x.id is distinct from s.current_render_id limit %(limit)s"
)
_DELETE = (
    "delete from public.renders r where r.id = %(id)s and not exists "
    "(select 1 from public.cv_sessions s where s.current_render_id = r.id)"
)


class PgRenderRepo:
    def __init__(self, pool: Any) -> None:
        self._pool = pool

    def add(
        self, user_id: str, session_id: str, *, pdf_path: str, content_hash: str, template_id: str
    ) -> str:
        params = {
            "user_id": user_id,
            "session_id": session_id,
            "pdf_path": pdf_path,
            "content_hash": content_hash,
            "template_id": template_id,
        }
        with map_db_errors(), self._pool.connection() as conn:
            row = conn.execute(_ADD, params).fetchone()
        if not row:
            # A concurrent insert of the same hash commits after our snapshot: look once more.
            with map_db_errors(), self._pool.connection() as conn:
                row = conn.execute(_EXISTING, params).fetchone()
        if not row:
            raise DbConflict  # the hash belongs to another user's or session's render
        return str(row["id"])

    def find(self, user_id: str, session_id: str, content_hash: str) -> dict[str, Any] | None:
        params = {"user_id": user_id, "session_id": session_id, "content_hash": content_hash}
        with map_db_errors(), self._pool.connection() as conn:
            row = conn.execute(_FIND, params).fetchone()
        return dict(row) if row else None

    def prunable(self, before: datetime, keep: int, limit: int) -> list[dict[str, Any]]:
        params = {"before": before, "keep": keep, "limit": limit}
        with map_db_errors(), self._pool.connection() as conn:
            rows = conn.execute(_PRUNABLE, params).fetchall()
        return [dict(row) for row in rows]

    def delete_render(self, render_id: str) -> bool:
        with map_db_errors(), self._pool.connection() as conn:
            cur = conn.execute(_DELETE, {"id": render_id})
        return bool(cur.rowcount == 1)

    def add_render(self, user_id: str, session_id: str, row: dict[str, Any]) -> str:
        params = {
            **row,
            "user_id": user_id,
            "session_id": session_id,
            "pages": Jsonb(row["pages"]),
            "warnings": Jsonb(row["warnings"]),
        }
        with map_db_errors(), self._pool.connection() as conn:
            conn.execute(_ADD_RENDER, params)
            found = conn.execute(
                _FIND,
                {"user_id": user_id, "session_id": session_id, "content_hash": row["content_hash"]},
            ).fetchone()
        if not found:
            raise DbConflict  # the hash belongs to another user's or session's render
        return str(found["id"])
