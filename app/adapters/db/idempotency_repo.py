"""public.idempotency_keys. A null status_code marks a request that is still running."""

from typing import Any

from psycopg.types.json import Jsonb

from app.adapters.db.errors import map_db_errors
from app.adapters.db.one_shot import autocommit
from app.ports.idempotency import BeginResult, InProgress, Mismatch, New, Replay
from app.ports.repositories import JsonDict

_INSERT = (
    "insert into public.idempotency_keys (user_id, key, route, request_hash) "
    "values (%(user_id)s, %(key)s, %(route)s, %(request_hash)s) "
    "on conflict (user_id, key) do nothing returning key"
)
_SELECT = (
    "select route, request_hash, response, status_code from public.idempotency_keys "
    "where user_id = %(user_id)s and key = %(key)s"
)
_COMPLETE = (
    "update public.idempotency_keys set response = %(response)s, status_code = %(status_code)s "
    "where user_id = %(user_id)s and key = %(key)s"
)
_RELEASE = "delete from public.idempotency_keys where user_id = %(user_id)s and key = %(key)s"
# Maintenance across all users, so deliberately not user scoped.
_PURGE = (
    "delete from public.idempotency_keys "
    "where created_at < now() - make_interval(hours => %(hours)s)"
)


class PgIdempotencyStore:
    def __init__(self, pool: Any) -> None:
        self._pool = pool

    def begin(self, user_id: str, key: str, route: str, request_hash: str) -> BeginResult:
        params = {"user_id": user_id, "key": key, "route": route, "request_hash": request_hash}
        with map_db_errors(), autocommit(self._pool) as conn:
            if conn.execute(_INSERT, params).fetchone() is not None:
                return New()
            row = conn.execute(_SELECT, params).fetchone()
        if row is None:  # released between the two statements: the client just retries
            return InProgress()
        if (row["route"], row["request_hash"]) != (route, request_hash):
            return Mismatch()
        if row["status_code"] is None:
            return InProgress()
        return Replay(int(row["status_code"]), row["response"])

    def complete(self, user_id: str, key: str, status_code: int, body: JsonDict) -> None:
        params = {
            "user_id": user_id,
            "key": key,
            "status_code": status_code,
            "response": Jsonb(body),
        }
        with map_db_errors(), autocommit(self._pool) as conn:
            conn.execute(_COMPLETE, params)

    def release(self, user_id: str, key: str) -> None:
        with map_db_errors(), autocommit(self._pool) as conn:
            conn.execute(_RELEASE, {"user_id": user_id, "key": key})

    def purge_older_than(self, hours: int) -> int:
        with map_db_errors(), self._pool.connection() as conn:
            return int(conn.execute(_PURGE, {"hours": hours}).rowcount)
