"""job_events access: append bumps jobs.event_seq and inserts the event in one statement."""

from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from app.adapters.db.errors import map_db_errors
from app.ports.jobs import JobEventRow
from app.ports.repositories import JsonDict

APPEND = (
    "with s as (update public.jobs set event_seq = event_seq + 1 where id = %s "
    "returning id, event_seq) "
    "insert into public.job_events (job_id, seq, type, payload) "
    "select id, event_seq, %s, %s from s returning seq"
)
AFTER = (
    "select job_id::text as job_id, seq, type, payload, created_at from public.job_events "
    "where job_id = %s and seq > %s order by seq limit %s"
)
PRUNE = "delete from public.job_events where created_at < %s"


class PgJobEventsRepo:
    def __init__(self, pool: Any) -> None:
        self._pool = pool

    def append(self, job_id: str, type: str, payload: JsonDict) -> int:
        with map_db_errors(), self._pool.connection() as conn:
            r = conn.execute(APPEND, (job_id, type, Jsonb(payload))).fetchone()
        if r is None:
            raise LookupError("job not found")
        return int(r["seq"])

    def after(self, job_id: str, after_seq: int, limit: int = 500) -> list[JobEventRow]:
        with map_db_errors(), self._pool.connection() as conn:
            rows = conn.execute(AFTER, (job_id, after_seq, limit)).fetchall()
        return [JobEventRow(**r) for r in rows]

    def prune(self, before: datetime) -> int:
        with map_db_errors(), self._pool.connection() as conn:
            cur = conn.execute(PRUNE, (before,))
        return int(cur.rowcount)
