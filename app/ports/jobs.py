"""Ports for the jobs and job_events tables. Sync: the worker calls them via to_thread."""

from dataclasses import dataclass
from datetime import datetime, timedelta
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
# Events whose UPDATE also adds 1 to enqueue_seq.
#
# The enqueue_seq protocol. A delivery is named `job:seq` and only claims a queued job that still
# has that seq; the claimed seq is then the run's identity (`if_seq`, heartbeat).
# - start, import: the job is inserted with FIRST_SEQ and its `enqueued_at`, and the delivery
#   carries that seq. If the delivery is never made, or the reaper overtakes it, see `reenqueue`.
# - resume: the job is already queued; `mark_enqueued` adds 1 and the delivery carries the new seq.
# - requeue: a run may still be out there with the old seq, so the seq moves in the same UPDATE as
#   the status, and the delivery carries the seq that UPDATE returned. No mark_enqueued after it.
# - a delivery lost or never made: `reenqueue` adds 1, once, for the reaper that read the seq.
FIRST_SEQ = 1
SEQ_BUMPING_EVENTS: frozenset[JobEvent] = frozenset({"requeue"})
JSON_FIELDS: frozenset[str] = frozenset({"result", "input"})
# How far back session_mismatches looks at ended jobs; the reaper meets them within minutes.
MISMATCH_WINDOW = timedelta(days=7)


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
    def letter_for_session(self, user_id: str, session_id: str) -> JobRow | None:
        """The newest cover letter job of this user's session."""
        ...

    def request_cancel(
        self, user_id: str, job_id: str, now: datetime, *, new_only: bool = False
    ) -> JobRow | None:
        """The user-scoped `cancel` CAS; clears `input`. new_only: not from `cancelling`, so
        only the request that moved the job wins."""
        ...

    # system
    def get_any(self, job_id: str) -> JobRow | None: ...
    def insert(self, conn: Any, row: JobRow) -> None: ...
    def create_limited(self, row: JobRow, per_hour: int) -> None:
        """Insert a job with no session or hold, in one transaction under the user's lock with
        the hourly count (every kind). Raises CreationRateLimited; then nothing is written."""
        ...

    # transitions
    def transition(
        self,
        job_id: str,
        event: JobEvent,
        now: datetime,
        *,
        if_seq: int | None = None,
        **fields: Any,
    ) -> JobRow | None:
        """The CAS on the statuses `event` is legal from; None when lost. `if_seq` also needs
        that enqueue_seq, so neither a reaper's old read nor a replaced run moves a job
        re-queued since; it is compared before a SEQ_BUMPING_EVENTS event moves the seq."""
        ...

    def claim(self, job_id: str, enqueue_seq: int, now: datetime) -> JobRow | None: ...
    # runtime updates
    def mark_enqueued(self, job_id: str, now: datetime) -> int:
        """The new seq for a queued job's delivery. LookupError when the job is not queued (any
        more): a live run keeps the seq it claimed."""
        ...

    def reenqueue(self, job_id: str, seq: int, now: datetime) -> int | None:
        """mark_enqueued for the reaper: only while still queued with `seq`, so of several
        reapers one gets the new seq and the others None."""
        ...

    def heartbeat(self, job_id: str, enqueue_seq: int, now: datetime) -> bool:
        """The beat of the run that claimed `enqueue_seq`; False once the job has moved on."""
        ...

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
    def session_mismatches(self, ended_before: datetime, alive_before: datetime) -> list[JobRow]:
        """Jobs that ended in the MISMATCH_WINDOW before `ended_before` whose session has not,
        and paused jobs, last alive before `alive_before`, whose session is not
        awaiting_input."""
        ...

    def for_holds(self, reservation_ids: list[str], session_ids: list[str]) -> list[JobRow]:
        """Every job of any of these reservations or sessions."""
        ...

    def with_leftover_checkpoints(self, since: datetime, before: datetime) -> list[JobRow]:
        """Jobs ended in [since, before) with an ended session that still has checkpoints
        (at most 100, oldest first)."""
        ...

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
