"""Ports for the jobs and job_events tables. Sync: the worker calls them via to_thread."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from app.domain.jobs.transitions import JobEvent
from app.ports.repositories import JsonDict

# Ordinal of the refund high-water mark; set_progress never lowers it.
REFUND_ORDER: tuple[str, ...] = ("not_analysed", "analysed", "rewrite_started")

# Columns `transition` may set beyond status/finished_at/updated_at (never interpolate others).
TRANSITION_FIELDS: frozenset[str] = frozenset(
    {
        "stage",
        "error_code",
        "expires_at",
        "result",
        "input",
        "cancel_requested_at",
        "reservation_id",
        "heartbeat_at",
        "started_at",
        "enqueued_at",
        "idempotency_key",  # cleared when an abandoned start frees its key
        "attempt",  # reset by a resume: each pause-to-pause phase has its own attempts
    }
)
JSON_FIELDS: frozenset[str] = frozenset({"result", "input"})


@dataclass(frozen=True)
class JobRow:
    id: str
    session_id: str | None
    user_id: str
    kind: str
    status: str
    stage: str | None = None
    attempt: int = 0
    enqueue_seq: int = 0
    event_seq: int = 0
    refund_progress: str = "not_analysed"
    heartbeat_at: datetime | None = None
    cancel_requested_at: datetime | None = None
    expires_at: datetime | None = None
    error_code: str | None = None
    reservation_id: str | None = None
    result: JsonDict | None = None
    created_at: datetime | None = None
    enqueued_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    input: JsonDict | None = None
    idempotency_key: str | None = None


@dataclass(frozen=True)
class JobEventRow:
    job_id: str
    seq: int
    type: str
    payload: JsonDict
    created_at: datetime | None = None


class JobsRepo(Protocol):
    # user-scoped
    def get(self, user_id: str, job_id: str) -> JobRow | None: ...
    def for_session(self, user_id: str, session_id: str) -> JobRow | None: ...
    def request_cancel(
        self, user_id: str, job_id: str, now: datetime, *, new_only: bool = False
    ) -> JobRow | None:
        """The user-scoped `cancel` CAS; clears `input`. new_only: not from `cancelling`, so
        only the request that moved the job wins."""
        ...

    # system
    def get_any(self, job_id: str) -> JobRow | None: ...
    def insert(self, conn: Any, row: JobRow) -> None: ...
    # transitions
    def transition(
        self, job_id: str, event: JobEvent, now: datetime, **fields: Any
    ) -> JobRow | None: ...
    def claim(self, job_id: str, enqueue_seq: int, now: datetime) -> JobRow | None: ...
    # runtime updates
    def mark_enqueued(self, job_id: str, now: datetime) -> int: ...
    def heartbeat(self, job_id: str, now: datetime) -> bool: ...
    def set_error_code(self, job_id: str, code: str, now: datetime) -> bool:
        """Note a code on an ended job; its status never changes."""
        ...

    def set_progress(
        self, job_id: str, stage: str | None, refund_progress: str | None, now: datetime
    ) -> None: ...
    # reaper queries
    def stale_running(self, before: datetime) -> list[JobRow]: ...
    def queued_since(self, before: datetime) -> list[JobRow]: ...
    def awaiting_expired(self, now: datetime) -> list[JobRow]: ...
    def cancelling_since(self, before: datetime) -> list[JobRow]: ...
    def terminal_with_held_reservation(self, before: datetime) -> list[JobRow]: ...
    # limits
    def count_cap(self, user_id: str) -> int: ...
    def created_since(self, user_id: str, since: datetime) -> tuple[int, datetime | None]: ...
    # imports
    def take_result(self, user_id: str, job_id: str, now: datetime) -> JsonDict | None: ...
    def clear_results(self, before: datetime, now: datetime) -> int: ...


class JobEventsRepo(Protocol):
    def append(self, job_id: str, type: str, payload: JsonDict) -> int: ...
    def after(self, job_id: str, after_seq: int, limit: int = 500) -> list[JobEventRow]: ...
    def prune(self, before: datetime) -> int: ...
