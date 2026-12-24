"""In-memory JobsRepo and JobEventsRepo with the same semantics as the SQL adapters."""

import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from app.adapters.db.errors import DbConflict
from app.adapters.db.job_limits import rate_window_start, refuse_over_limit
from app.domain.jobs.status import CAP_COUNTED, TERMINAL
from app.domain.jobs.transitions import JobEvent, next_status, sources
from app.domain.sessions.status import TERMINAL_STATUSES
from app.ports.jobs import (
    MISMATCH_WINDOW,
    REFUND_ORDER,
    SEQ_BUMPING_EVENTS,
    TRANSITION_FIELDS,
    JobEventRow,
    JobRow,
)
from app.ports.repositories import JsonDict


class MemoryJobsRepo:
    def __init__(self) -> None:
        self.rows: dict[str, JobRow] = {}
        self.held_reservations: set[str] = set()  # stands in for credit_reservations.status
        # Stand-ins for the joined tables; FakeBackend wires the first two to its other fakes.
        self.is_held: Callable[[str], bool] = self.held_reservations.__contains__
        self.session_status: Callable[[str], str | None] = lambda sid: None
        self.has_checkpoint: Callable[[str], bool] = lambda sid: False
        self.lock = threading.RLock()

    def _put(self, row: JobRow, **changes: Any) -> JobRow:
        new = replace(row, **changes)
        self.rows[row.id] = new
        return new

    def get(self, user_id: str, job_id: str) -> JobRow | None:
        r = self.rows.get(job_id)
        return r if r and r.user_id == user_id else None

    def for_session(self, user_id: str, session_id: str) -> JobRow | None:
        for r in self.rows.values():
            if r.user_id == user_id and r.session_id == session_id and r.kind == "generate":
                return r
        return None

    def letter_for_session(self, user_id: str, session_id: str) -> JobRow | None:
        for r in reversed(list(self.rows.values())):  # insertion order = age
            if (r.user_id, r.session_id, r.kind) == (user_id, session_id, "cover_letter"):
                return r
        return None

    def get_any(self, job_id: str) -> JobRow | None:
        return self.rows.get(job_id)

    def insert(self, conn: Any, row: JobRow) -> None:
        with self.lock:
            # unique (user_id, idempotency_key); NULL keys never collide, as in Postgres
            if row.idempotency_key is not None and any(
                (r.user_id, r.idempotency_key) == (row.user_id, row.idempotency_key)
                for r in self.rows.values()
            ):
                raise DbConflict
            self.rows[row.id] = row

    def create_limited(self, row: JobRow, per_hour: int) -> None:
        if row.created_at is None:
            raise ValueError("a limited job needs created_at")
        with self.lock:
            made, oldest = self.created_since(row.user_id, rate_window_start(row.created_at))
            refuse_over_limit(made, oldest, per_hour, row.created_at)
            self.insert(None, row)

    def request_cancel(
        self, user_id: str, job_id: str, now: datetime, *, new_only: bool = False
    ) -> JobRow | None:
        with self.lock:
            r = self.get(user_id, job_id)
            if r is None or (new_only and r.status == "cancelling"):
                return None
            return self.transition(job_id, "cancel", now, cancel_requested_at=now, input=None)

    def set_error_code(self, job_id: str, code: str, now: datetime) -> bool:
        with self.lock:
            r = self.rows.get(job_id)
            if r is None or r.status not in TERMINAL:
                return False
            self._put(r, error_code=code)
            return True

    def transition(
        self,
        job_id: str,
        event: JobEvent,
        now: datetime,
        *,
        if_seq: int | None = None,
        **fields: Any,
    ) -> JobRow | None:
        unknown = sorted(set(fields) - TRANSITION_FIELDS)
        if unknown:
            raise ValueError(f"jobs columns not settable by transition: {', '.join(unknown)}")
        with self.lock:
            r = self.rows.get(job_id)
            if r is None or r.status not in sources(event):
                return None
            if if_seq is not None and r.enqueue_seq != if_seq:
                return None
            target = next_status(r.status, event)  # type: ignore[arg-type]
            changes: JsonDict = dict(fields)
            if event in SEQ_BUMPING_EVENTS:
                changes["enqueue_seq"] = r.enqueue_seq + 1
            if "cancel_requested_at" in fields and r.cancel_requested_at is not None:
                changes["cancel_requested_at"] = r.cancel_requested_at  # first request stands
            if target in TERMINAL:
                changes["finished_at"] = now
            return self._put(r, status=target, **changes)

    def claim(self, job_id: str, enqueue_seq: int, now: datetime) -> JobRow | None:
        with self.lock:
            r = self.rows.get(job_id)
            if r is None or r.status not in sources("claim") or r.enqueue_seq != enqueue_seq:
                return None
            return self._put(
                r,
                status=next_status("queued", "claim"),
                attempt=r.attempt + 1,
                started_at=now,
                heartbeat_at=now,
            )

    def mark_enqueued(self, job_id: str, now: datetime) -> int:
        with self.lock:
            r = self.rows.get(job_id)
            if r is None or r.status != "queued":
                raise LookupError("no queued job")
            return self._put(r, enqueue_seq=r.enqueue_seq + 1, enqueued_at=now).enqueue_seq

    def reenqueue(self, job_id: str, seq: int, now: datetime) -> int | None:
        with self.lock:
            r = self.rows.get(job_id)
            if r is None or r.status != "queued" or r.enqueue_seq != seq:
                return None
            return self._put(r, enqueue_seq=seq + 1, enqueued_at=now).enqueue_seq

    def heartbeat(self, job_id: str, enqueue_seq: int, now: datetime) -> bool:
        with self.lock:
            r = self.rows.get(job_id)
            if r is None or r.status not in ("running", "cancelling"):
                return False
            if r.enqueue_seq != enqueue_seq:
                return False
            self._put(r, heartbeat_at=now)
            return True

    def set_progress(
        self, job_id: str, stage: str | None, refund_progress: str | None, now: datetime
    ) -> None:
        if refund_progress is not None and refund_progress not in REFUND_ORDER:
            raise ValueError("unknown refund_progress")
        with self.lock:
            r = self.rows.get(job_id)
            if r is None:
                return
            best = r.refund_progress
            if refund_progress is not None and REFUND_ORDER.index(
                refund_progress
            ) > REFUND_ORDER.index(best):
                best = refund_progress
            self._put(r, stage=stage if stage is not None else r.stage, refund_progress=best)

    def _where(self, pred: Any, key: Any = None) -> list[JobRow]:
        hits = [r for r in list(self.rows.values()) if pred(r)]
        return sorted(hits, key=key) if key else hits

    def stale_running(self, before: datetime) -> list[JobRow]:
        return self._where(
            lambda r: (
                r.status in ("running", "cancelling")
                and r.heartbeat_at is not None
                and r.heartbeat_at < before
            ),
            key=lambda r: r.heartbeat_at,
        )

    def queued_since(self, before: datetime) -> list[JobRow]:
        return self._where(
            lambda r: r.status == "queued" and (r.enqueued_at or r.created_at or before) < before,
            key=lambda r: r.created_at,
        )

    def awaiting_expired(self, now: datetime) -> list[JobRow]:
        return self._where(
            lambda r: (
                r.status == "awaiting_input" and r.expires_at is not None and r.expires_at <= now
            ),
            key=lambda r: r.expires_at,
        )

    def cancelling_since(self, before: datetime) -> list[JobRow]:
        return self._where(
            lambda r: (
                r.status == "cancelling"
                and r.cancel_requested_at is not None
                and r.cancel_requested_at < before
            ),
            key=lambda r: r.cancel_requested_at,
        )

    def terminal_with_held_reservation(self, before: datetime) -> list[JobRow]:
        return self._where(
            lambda r: (
                r.status in TERMINAL
                and r.finished_at is not None
                and r.finished_at < before
                and r.reservation_id is not None
                and self.is_held(r.reservation_id)
            ),
            key=lambda r: r.finished_at,
        )

    def session_mismatches(self, ended_before: datetime, alive_before: datetime) -> list[JobRow]:
        def split(r: JobRow) -> bool:
            session = self.session_status(r.session_id) if r.session_id else None
            if session is None:
                return False
            if r.status == "awaiting_input":
                alive = r.heartbeat_at or r.created_at
                return session != "awaiting_input" and alive is not None and alive < alive_before
            ended = r.status in TERMINAL and r.finished_at is not None
            if not ended or session in TERMINAL_STATUSES:
                return False
            return ended_before - MISMATCH_WINDOW <= r.finished_at < ended_before  # type: ignore[operator]

        return self._where(split)

    def for_holds(self, reservation_ids: list[str], session_ids: list[str]) -> list[JobRow]:
        return self._where(
            lambda r: r.reservation_id in reservation_ids or r.session_id in session_ids
        )

    def with_leftover_checkpoints(self, since: datetime, before: datetime) -> list[JobRow]:
        def leftover(r: JobRow) -> bool:
            if r.status not in TERMINAL or r.session_id is None or r.finished_at is None:
                return False
            ended = self.session_status(r.session_id) in TERMINAL_STATUSES
            return ended and since <= r.finished_at < before and self.has_checkpoint(r.session_id)

        return self._where(leftover, key=lambda r: r.finished_at)[:100]

    def count_cap(self, user_id: str) -> int:
        return len(
            self._where(
                lambda r: r.user_id == user_id and r.kind == "generate" and r.status in CAP_COUNTED
            )
        )

    def created_since(self, user_id: str, since: datetime) -> tuple[int, datetime | None]:
        made = [
            r.created_at
            for r in self.rows.values()
            if r.user_id == user_id and r.created_at is not None and r.created_at >= since
        ]
        return len(made), min(made) if made else None

    def take_result(self, user_id: str, job_id: str, now: datetime) -> JsonDict | None:
        with self.lock:
            r = self.get(user_id, job_id)
            if r is None or r.result is None:
                return None
            self._put(r, result=None)
            return r.result

    def clear_results(self, before: datetime, now: datetime) -> int:
        with self.lock:
            hits = [r for r in self.rows.values() if r.result is not None and r.finished_at]
            hits = [r for r in hits if r.finished_at < before]  # type: ignore[operator]
            for r in hits:
                self._put(r, result=None)
            return len(hits)


class MemoryJobEventsRepo:
    def __init__(
        self, jobs: MemoryJobsRepo, now: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._jobs = jobs
        self._now = now
        self.events: list[JobEventRow] = []

    def append(self, job_id: str, type: str, payload: JsonDict) -> int:
        with self._jobs.lock:
            r = self._jobs.rows.get(job_id)
            if r is None:
                raise LookupError("job not found")
            seq = r.event_seq + 1
            self._jobs.rows[job_id] = replace(r, event_seq=seq)
            self.events.append(JobEventRow(job_id, seq, type, dict(payload), self._now()))
            return seq

    def after(self, job_id: str, after_seq: int, limit: int = 500) -> list[JobEventRow]:
        hits = [e for e in self.events if e.job_id == job_id and e.seq > after_seq]
        return sorted(hits, key=lambda e: e.seq)[:limit]

    def prune(self, before: datetime) -> int:
        keep = [e for e in self.events if e.created_at is None or e.created_at >= before]
        n = len(self.events) - len(keep)
        self.events = keep
        return n
