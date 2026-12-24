"""photos: one row per uploaded photo; master_profiles.photo_id points at the current one."""

from typing import Any

from psycopg.types.json import Jsonb

from app.adapters.db.errors import map_db_errors
from app.ports.repositories import JsonDict

_CURRENT = (
    "select p.id::text as id, p.storage_path, p.width, p.height, p.sha256 from public.photos p "
    "join public.master_profiles m on m.photo_id = p.id "
    "where m.user_id = %(user_id)s and m.is_default"
)
_INSERT = (
    "insert into public.photos (id, user_id, storage_path, width, height, sha256) "
    "values (%(id)s, %(user_id)s, %(storage_path)s, %(width)s, %(height)s, %(sha256)s)"
)
_ATTACH = (
    "insert into public.master_profiles (user_id, is_default, cv_data, photo_id) "
    "values (%(user_id)s, true, %(empty)s, %(id)s) "
    "on conflict (user_id) where is_default do update set photo_id = excluded.photo_id"
)
_DETACH = (
    "update public.master_profiles set photo_id = null where user_id = %(user_id)s and is_default"
)
# One writer per user at a time, so two uploads cannot both see the same previous photo.
_LOCK = "select pg_advisory_xact_lock(hashtextextended(%(user_id)s, 0))"
_DELETE = "delete from public.photos where id = %(id)s and user_id = %(user_id)s"


class PgPhotoRepo:
    def __init__(self, pool: Any) -> None:
        self._pool = pool

    def current(self, user_id: str) -> JsonDict | None:
        with map_db_errors(), self._pool.connection() as conn:
            row = conn.execute(_CURRENT, {"user_id": user_id}).fetchone()
        return dict(row) if row else None

    def replace(self, user_id: str, photo: JsonDict) -> JsonDict | None:
        with map_db_errors(), self._pool.connection() as conn:
            conn.execute(_LOCK, {"user_id": user_id})
            previous = conn.execute(_CURRENT, {"user_id": user_id}).fetchone()
            conn.execute(_INSERT, {**photo, "user_id": user_id})
            conn.execute(_ATTACH, {"user_id": user_id, "id": photo["id"], "empty": Jsonb({})})
            if previous:
                conn.execute(_DELETE, {"id": previous["id"], "user_id": user_id})
        return dict(previous) if previous else None

    def clear(self, user_id: str) -> JsonDict | None:
        with map_db_errors(), self._pool.connection() as conn:
            conn.execute(_LOCK, {"user_id": user_id})
            previous = conn.execute(_CURRENT, {"user_id": user_id}).fetchone()
            if not previous:
                return None
            conn.execute(_DETACH, {"user_id": user_id})
            conn.execute(_DELETE, {"id": previous["id"], "user_id": user_id})
        return dict(previous)
