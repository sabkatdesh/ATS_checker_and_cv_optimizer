"""jobs access for app_backend. Transitions are conditional UPDATEs: the loser gets None."""

from dataclasses import fields as dc_fields
from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from app.adapters.db import jobs_sql as q
from app.adapters.db.errors import map_db_errors
from app.adapters.db.job_limits import rate_retry_after, rate_window_start
from app.adapters.db.one_shot import autocommit
from app.domain.jobs.errors import CreationRateLimited
from app.domain.jobs.status import CAP_COUNTED
from app.domain.jobs.transitions import JobEvent, next_status, sources
from app.ports.jobs import JSON_FIELDS, MISMATCH_WINDOW, REFUND_ORDER, JobRow
from app.ports.repositories import JsonDict, is_uuid

_ROW_FIELDS = {f.name for f in dc_fields(JobRow)}
_INSERT_ORDER = (
    "id session_id user_id kind status stage attempt enqueue_seq event_seq refund_progress "
    "heartbeat_at cancel_requested_at expires_at error_code reservation_id result input "
    "idempotency_key enqueued_at started_at finished_at created_at"
).split()


def _row(r: JsonDict) -> JobRow:
    return JobRow(**{k: v for k, v in r.items() if k in _ROW_FIELDS})


def _json(v: Any) -> Any:
    return Jsonb(v) if v is not None else None


def insert_job(conn: Any, row: JobRow) -> None:
    """Insert on the caller's connection (and so in its transaction)."""
    values = [
        _json(getattr(row, c)) if c in JSON_FIELDS else getattr(row, c) for c in _INSERT_ORDER
    ]
    conn.execute(q.INSERT, values)


def job_json(row: JobRow) -> Jsonb:
    """The row for the SQL functions that insert one; Postgres keeps the microseconds."""
    values = {c: getattr(row, c) for c in _INSERT_ORDER}
    return Jsonb({c: v.isoformat() if isinstance(v, datetime) else v for c, v in values.items()})


class PgJobsRepo:
    def __init__(self, pool: Any) -> None:
        self._pool = pool

    def _one(self, sql: str, params: Any) -> JobRow | None:
        with map_db_errors(), self._pool.connection() as conn:
            r = conn.execute(sql, params).fetchone()
        return _row(r) if r else None

    def _many(self, sql: str, params: Any) -> list[JobRow]:
        with map_db_errors(), self._pool.connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [_row(r) for r in rows]

    def get(self, user_id: str, job_id: str) -> JobRow | None:
        return self._one(q.GET, (user_id, job_id)) if is_uuid(job_id) else None

    def for_session(self, user_id: str, session_id: str) -> JobRow | None:
        return self._one(q.FOR_SESSION, (user_id, session_id)) if is_uuid(session_id) else None

    def letter_for_session(self, user_id: str, session_id: str) -> JobRow | None:
        if not is_uuid(session_id):
            return None
        return self._one(q.LETTER_FOR_SESSION, (user_id, session_id))

    def get_any(self, job_id: str) -> JobRow | None:
        return self._one(q.GET_ANY, (job_id,)) if is_uuid(job_id) else None

    def insert(self, conn: Any, row: JobRow) -> None:
        insert_job(conn, row)

    def create_limited(self, row: JobRow, per_hour: int) -> None:
        if row.created_at is None:
            raise ValueError("a limited job needs created_at")
        params = (row.user_id, job_json(row), per_hour, rate_window_start(row.created_at))
        with map_db_errors(), autocommit(self._pool) as conn:
            r = conn.execute(q.CREATE_LIMITED, params).fetchone()
        if not r["created"]:
            raise CreationRateLimited(per_hour, rate_retry_after(r["oldest"], row.created_at))

    def request_cancel(
        self, user_id: str, job_id: str, now: datetime, *, new_only: bool = False
    ) -> JobRow | None:
        # A cancelled row never keeps the user's answers; the first request time stands.
        fields = {"cancel_requested_at": now, "input": None}
        skip = frozenset({"cancelling"}) if new_only else frozenset()
        return self._transition(job_id, "cancel", now, fields, user_id, skip)

    def transition(
        self,
        job_id: str,
        event: JobEvent,
        now: datetime,
        *,
        if_seq: int | None = None,
        **fields: Any,
    ) -> JobRow | None:
        return self._transition(job_id, event, now, fields, None, if_seq=if_seq)

    def _transition(
        self,
        job_id: str,
        event: JobEvent,
        now: datetime,
        fields: JsonDict,
        user_id: str | None,
        skip: frozenset[str] = frozenset(),
        if_seq: int | None = None,
    ) -> JobRow | None:
        sql = q.transition_sql(
            event, fields, user_scoped=user_id is not None, seq_guard=if_seq is not None
        )
        if not is_uuid(job_id):
            return None
        params: JsonDict = {col: _json(v) if col in JSON_FIELDS else v for col, v in fields.items()}
        params.update(job_id=job_id, now=now, sources=sorted(sources(event) - skip))
        if user_id is not None:
            params["user_id"] = user_id
        if if_seq is not None:
            params["if_seq"] = if_seq
        return self._one(sql, params)

    def claim(self, job_id: str, enqueue_seq: int, now: datetime) -> JobRow | None:
        if not is_uuid(job_id):
            return None
        params = (
            next_status("queued", "claim"),
            now,
            now,
            now,
            job_id,
            sorted(sources("claim")),
            enqueue_seq,
        )
        return self._one(q.CLAIM, params)

    def mark_enqueued(self, job_id: str, now: datetime) -> int:
        with map_db_errors(), self._pool.connection() as conn:
            r = conn.execute(q.MARK_ENQUEUED, (now, now, job_id)).fetchone()
        if r is None:
            raise LookupError("no queued job")
        return int(r["enqueue_seq"])

    def reenqueue(self, job_id: str, seq: int, now: datetime) -> int | None:
        with map_db_errors(), self._pool.connection() as conn:
            r = conn.execute(q.REENQUEUE, (now, now, job_id, seq)).fetchone()
        return int(r["enqueue_seq"]) if r else None

    def set_error_code(self, job_id: str, code: str, now: datetime) -> bool:
        if not is_uuid(job_id):
            return False
        with map_db_errors(), self._pool.connection() as conn:
            cur = conn.execute(q.SET_ERROR_CODE, (code, now, job_id))
        return bool(cur.rowcount == 1)

    def heartbeat(self, job_id: str, enqueue_seq: int, now: datetime) -> bool:
        with map_db_errors(), self._pool.connection() as conn:
            cur = conn.execute(q.HEARTBEAT, (now, now, job_id, enqueue_seq))
        return bool(cur.rowcount == 1)

    def set_progress(
        self, job_id: str, stage: str | None, refund_progress: str | None, now: datetime
    ) -> None:
        if refund_progress is not None and refund_progress not in REFUND_ORDER:
            raise ValueError("unknown refund_progress")
        with map_db_errors(), self._pool.connection() as conn:
            conn.execute(q.SET_PROGRESS, (stage, now, refund_progress, job_id))

    def stale_running(self, before: datetime) -> list[JobRow]:
        return self._many(q.STALE_RUNNING, (before,))

    def queued_since(self, before: datetime) -> list[JobRow]:
        return self._many(q.QUEUED_SINCE, (before,))

    def awaiting_expired(self, now: datetime) -> list[JobRow]:
        return self._many(q.AWAITING_EXPIRED, (now,))

    def cancelling_since(self, before: datetime) -> list[JobRow]:
        return self._many(q.CANCELLING_SINCE, (before,))

    def terminal_with_held_reservation(self, before: datetime) -> list[JobRow]:
        return self._many(q.TERMINAL_HELD, (q.TERMINAL_LIST, before))

    def session_mismatches(self, ended_before: datetime, alive_before: datetime) -> list[JobRow]:
        params = {
            "ended": q.TERMINAL_LIST,
            "session_ended": q.SESSION_TERMINAL_LIST,
            "ended_before": ended_before,
            "ended_after": ended_before - MISMATCH_WINDOW,
            "alive_before": alive_before,
        }
        return self._many(q.SESSION_MISMATCHES, params)

    def for_holds(self, reservation_ids: list[str], session_ids: list[str]) -> list[JobRow]:
        return self._many(q.FOR_HOLDS, (reservation_ids, session_ids))

    def with_leftover_checkpoints(self, since: datetime, before: datetime) -> list[JobRow]:
        params = (q.TERMINAL_LIST, q.SESSION_TERMINAL_LIST, since, before)
        return self._many(q.LEFTOVER_CHECKPOINTS, params)

    def count_cap(self, user_id: str) -> int:
        with map_db_errors(), self._pool.connection() as conn:
            r = conn.execute(q.COUNT_CAP, (user_id, sorted(CAP_COUNTED))).fetchone()
        return int(r["n"])

    def created_since(self, user_id: str, since: datetime) -> tuple[int, datetime | None]:
        with map_db_errors(), self._pool.connection() as conn:
            r = conn.execute(q.CREATED_SINCE, (user_id, since)).fetchone()
        return int(r["n"]), r["oldest"]

    def take_result(self, user_id: str, job_id: str, now: datetime) -> JsonDict | None:
        if not is_uuid(job_id):
            return None
        with map_db_errors(), self._pool.connection() as conn:
            r = conn.execute(q.TAKE_RESULT, (user_id, job_id, now)).fetchone()
        return dict(r["result"]) if r else None

    def clear_results(self, before: datetime, now: datetime) -> int:
        with map_db_errors(), self._pool.connection() as conn:
            cur = conn.execute(q.CLEAR_RESULTS, (now, before))
        return int(cur.rowcount)
