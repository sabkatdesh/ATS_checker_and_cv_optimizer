"""JobsRepo / JobEventsRepo contract: memory fake offline, Postgres under M6_LIVE=1."""

import os
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.domain.common import uuid7
from app.ports.jobs import JobEventsRepo, JobRow, JobsRepo
from tests.fakes.memory_jobs_repo import MemoryJobEventsRepo, MemoryJobsRepo

T0 = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
LIVE = os.environ.get("M6_LIVE") == "1"
# Live runs need two existing profiles (auth users): M6_LIVE_USER_A / M6_LIVE_USER_B.
USER = os.environ.get("M6_LIVE_USER_A", "") if LIVE else "00000000-0000-4000-8000-000000000001"
OTHER = os.environ.get("M6_LIVE_USER_B", "") if LIVE else "00000000-0000-4000-8000-000000000002"


@dataclass
class Harness:
    jobs: JobsRepo
    events: JobEventsRepo
    _add: Any
    backdate: Any  # (job_id, seq, when) -> sets only that event's created_at

    def add(self, **kw: Any) -> JobRow:
        kw.setdefault("id", uuid7())
        kw.setdefault("session_id", uuid7())
        kw.setdefault("user_id", USER)
        kw.setdefault("kind", "generate")
        kw.setdefault("status", "queued")
        kw.setdefault("created_at", T0)
        row = JobRow(**kw)
        self._add(row)
        return row


def _memory() -> Iterator[Harness]:
    jobs = MemoryJobsRepo()
    jobs.session_status = lambda sid: "draft"  # as _pg inserts them
    events = MemoryJobEventsRepo(jobs)

    def backdate(job_id: str, seq: int, when: datetime) -> None:
        events.events = [
            replace(e, created_at=when) if (e.job_id, e.seq) == (job_id, seq) else e
            for e in events.events
        ]

    yield Harness(jobs, events, lambda row: jobs.insert(None, row), backdate)


def _pg() -> Iterator[Harness]:
    if not LIVE:
        pytest.skip("Postgres contract runs only with M6_LIVE=1 (live gate, Task 15)")
    if not (USER and OTHER):
        pytest.fail("M6_LIVE=1 needs M6_LIVE_USER_A and M6_LIVE_USER_B (existing profile ids)")
    from app.adapters.db.job_events_repo import PgJobEventsRepo
    from app.adapters.db.jobs_repo import PgJobsRepo
    from app.adapters.db.pool import make_pool
    from app.config.db_settings import DbSettings

    pool = make_pool(DbSettings(dsn=os.environ["DB__DSN"]))
    pool.open()
    jobs = PgJobsRepo(pool)
    sessions: list[str] = []
    # Needs migration 20261218000000_job_runtime.sql: it makes jobs.session_id nullable for
    # import_profile jobs (session_id=None rows below), so the live DB must have it applied.

    def backdate(job_id: str, seq: int, when: datetime) -> None:
        with pool.connection() as conn:
            conn.execute(
                "update public.job_events set created_at = %s where job_id = %s and seq = %s",
                (when, job_id, seq),
            )

    def add(row: JobRow) -> None:
        with pool.connection() as conn:
            if row.session_id is not None:  # jobs.session_id references cv_sessions
                conn.execute(
                    "insert into public.cv_sessions (id, user_id, status) values (%s, %s, 'draft') "
                    "on conflict (id) do nothing",
                    (row.session_id, row.user_id),
                )
                sessions.append(row.session_id)
            jobs.insert(conn, row)

    try:
        yield Harness(jobs, PgJobEventsRepo(pool), add, backdate)
    finally:
        with pool.connection() as conn:  # cascades to jobs and job_events
            conn.execute("delete from public.cv_sessions where id = any(%s)", (sessions,))
            conn.execute(
                "delete from public.jobs where user_id = any(%s) and session_id is null",
                ([USER, OTHER],),
            )
        pool.close()


@pytest.fixture(params=["memory", "pg"])
def h(request: pytest.FixtureRequest) -> Iterator[Harness]:
    yield from (_memory() if request.param == "memory" else _pg())


def test_transition_wins_once(h: Harness) -> None:
    job = h.add(status="running")
    first = h.jobs.transition(job.id, "succeed", T0)
    second = h.jobs.transition(job.id, "fail", T0, error_code="X")
    assert first is not None and first.status == "succeeded" and first.finished_at == T0
    assert second is None
    assert h.jobs.get_any(job.id).status == "succeeded"  # type: ignore[union-attr]


def test_transition_rejects_unwhitelisted_column(h: Harness) -> None:
    job = h.add(status="running")
    with pytest.raises(ValueError):
        h.jobs.transition(job.id, "succeed", T0, status="queued")


def test_claim_requires_queued_and_seq(h: Harness) -> None:
    job = h.add(status="queued", enqueue_seq=2)
    assert h.jobs.claim(job.id, 1, T0) is None
    won = h.jobs.claim(job.id, 2, T0)
    assert won is not None and won.status == "running" and won.started_at == T0
    assert won.heartbeat_at == T0
    assert h.jobs.claim(job.id, 2, T0) is None
    assert h.jobs.claim(uuid7(), 0, T0) is None


def test_claim_increments_attempt(h: Harness) -> None:
    job = h.add(status="queued", enqueue_seq=1)
    assert h.jobs.claim(job.id, 1, T0).attempt == 1  # type: ignore[union-attr]
    h.jobs.transition(job.id, "requeue", T0)
    assert h.jobs.claim(job.id, 2, T0).attempt == 2  # type: ignore[union-attr]


def test_mark_enqueued_and_heartbeat(h: Harness) -> None:
    job = h.add(status="queued")
    assert h.jobs.mark_enqueued(job.id, T0) == 1
    assert h.jobs.mark_enqueued(job.id, T0) == 2
    assert h.jobs.heartbeat(job.id, 2, T0) is False
    h.jobs.claim(job.id, 2, T0)
    assert h.jobs.heartbeat(job.id, 1, T0 + timedelta(seconds=20)) is False  # an older run's
    assert h.jobs.heartbeat(job.id, 2, T0 + timedelta(seconds=15)) is True
    assert h.jobs.get_any(job.id).heartbeat_at == T0 + timedelta(seconds=15)  # type: ignore[union-attr]


@pytest.mark.parametrize("status", ["running", "cancelling", "awaiting_input", "cancelled"])
def test_mark_enqueued_leaves_a_job_that_is_not_queued(h: Harness, status: str) -> None:
    """A bump under a live run would cost it its result."""
    job = h.add(status=status, enqueue_seq=2)
    with pytest.raises(LookupError):
        h.jobs.mark_enqueued(job.id, T0)
    row = h.jobs.get_any(job.id)
    assert row is not None and (row.status, row.enqueue_seq) == (status, 2)


def test_set_progress_never_lowers(h: Harness) -> None:
    job = h.add(status="running")
    h.jobs.set_progress(job.id, "rewrite", "rewrite_started", T0)
    h.jobs.set_progress(job.id, "analyse", "analysed", T0)
    h.jobs.set_progress(job.id, None, None, T0)
    got = h.jobs.get_any(job.id)
    assert got is not None and got.refund_progress == "rewrite_started"
    assert got.stage == "analyse"
    h.jobs.set_progress(job.id, "x", "analysed", T0)
    assert h.jobs.get_any(job.id).refund_progress == "rewrite_started"  # type: ignore[union-attr]


def test_request_cancel_other_user_none(h: Harness) -> None:
    job = h.add(status="running")
    assert h.jobs.request_cancel(OTHER, job.id, T0) is None
    assert h.jobs.get_any(job.id).status == "running"  # type: ignore[union-attr]
    assert h.jobs.get(OTHER, job.id) is None


def test_request_cancel_sets_time_once(h: Harness) -> None:
    job = h.add(status="running")
    first = h.jobs.request_cancel(USER, job.id, T0)
    again = h.jobs.request_cancel(USER, job.id, T0 + timedelta(seconds=9))
    assert first is not None and first.status == "cancelling"
    assert again is not None and again.cancel_requested_at == T0
    queued = h.add(status="queued")
    done = h.jobs.request_cancel(USER, queued.id, T0)
    assert done is not None and done.status == "cancelled" and done.finished_at == T0
    assert h.jobs.request_cancel(USER, h.add(status="succeeded").id, T0) is None


def test_request_cancel_new_only_loses_on_cancelling_and_clears_input(h: Harness) -> None:
    job = h.add(status="running")
    assert h.jobs.request_cancel(USER, job.id, T0, new_only=True) is not None
    assert h.jobs.request_cancel(USER, job.id, T0, new_only=True) is None  # already cancelling
    paused = h.add(status="awaiting_input", input={"reply": "answers"})
    done = h.jobs.request_cancel(USER, paused.id, T0, new_only=True)
    assert done is not None and done.status == "cancelled" and done.input is None


def test_set_error_code_only_on_ended_jobs(h: Harness) -> None:
    ended = h.add(status="succeeded")
    assert h.jobs.set_error_code(ended.id, "DELIVERY_LOST", T0) is True
    got = h.jobs.get_any(ended.id)
    assert got is not None and (got.status, got.error_code) == ("succeeded", "DELIVERY_LOST")
    live = h.add(status="running")
    assert h.jobs.set_error_code(live.id, "X", T0) is False
    assert h.jobs.get_any(live.id).error_code is None  # type: ignore[union-attr]


def test_append_seq_monotonic_no_gaps(h: Harness) -> None:
    job = h.add(status="running")
    seqs = [h.events.append(job.id, "progress", {"pct": i}) for i in range(100)]
    assert seqs == list(range(1, 101))
    assert h.jobs.get_any(job.id).event_seq == 100  # type: ignore[union-attr]
    other = h.add(status="running")
    assert h.events.append(other.id, "progress", {}) == 1


def test_after_returns_strictly_greater(h: Harness) -> None:
    job = h.add(status="running")
    for i in range(10):
        h.events.append(job.id, "progress", {"i": i})
    got = h.events.after(job.id, 7)
    assert [e.seq for e in got] == [8, 9, 10]
    assert [e.seq for e in h.events.after(job.id, 0, limit=4)] == [1, 2, 3, 4]
    assert h.events.after(job.id, 10) == []
    assert got[0].payload == {"i": 7}


def test_take_result_once(h: Harness) -> None:
    job = h.add(kind="import_profile", session_id=None, status="succeeded", result={"a": 1})
    assert h.jobs.take_result(OTHER, job.id, T0) is None
    assert h.jobs.take_result(USER, job.id, T0) == {"a": 1}
    assert h.jobs.take_result(USER, job.id, T0) is None


def test_count_cap_ignores_awaiting_and_imports(h: Harness) -> None:
    for status in ("queued", "running", "cancelling", "awaiting_input", "succeeded", "failed"):
        h.add(status=status)
    h.add(kind="import_profile", session_id=None, status="running")
    h.add(user_id=OTHER, status="running")
    assert h.jobs.count_cap(USER) == 3


def test_created_since(h: Harness) -> None:
    h.add(created_at=T0 - timedelta(hours=2))
    h.add(created_at=T0 - timedelta(minutes=30))
    h.add(created_at=T0 - timedelta(minutes=10))
    n, oldest = h.jobs.created_since(USER, T0 - timedelta(hours=1))
    assert n == 2 and oldest == T0 - timedelta(minutes=30)
    assert h.jobs.created_since(OTHER, T0 - timedelta(hours=1)) == (0, None)


def test_reaper_queries(h: Harness) -> None:
    stale = h.add(status="running", heartbeat_at=T0 - timedelta(seconds=100))
    h.add(status="running", heartbeat_at=T0 - timedelta(seconds=5))
    old_q = h.add(status="queued", created_at=T0 - timedelta(minutes=11))
    h.add(status="queued", created_at=T0 - timedelta(minutes=1))
    expired = h.add(status="awaiting_input", expires_at=T0 - timedelta(seconds=1))
    h.add(status="awaiting_input", expires_at=T0 + timedelta(hours=1))
    canc = h.add(status="cancelling", cancel_requested_at=T0 - timedelta(minutes=3))
    cutoff = T0 - timedelta(seconds=90)
    assert [r.id for r in h.jobs.stale_running(cutoff)] == [stale.id]
    assert [r.id for r in h.jobs.queued_since(T0 - timedelta(minutes=10))] == [old_q.id]
    assert [r.id for r in h.jobs.awaiting_expired(T0)] == [expired.id]
    assert [r.id for r in h.jobs.cancelling_since(T0 - timedelta(minutes=2))] == [canc.id]


def test_clear_results_and_prune(h: Harness) -> None:
    old = h.add(
        kind="import_profile",
        session_id=None,
        status="succeeded",
        result={"a": 1},
        finished_at=T0 - timedelta(hours=25),
    )
    new = h.add(
        kind="import_profile",
        session_id=None,
        status="succeeded",
        result={"b": 1},
        finished_at=T0 - timedelta(hours=1),
    )
    assert h.jobs.clear_results(T0 - timedelta(hours=24), T0) == 1
    assert h.jobs.get_any(old.id).result is None  # type: ignore[union-attr]
    assert h.jobs.get_any(new.id).result == {"b": 1}  # type: ignore[union-attr]
    job = h.add(status="running")
    h.events.append(job.id, "progress", {"old": True})
    h.events.append(job.id, "progress", {"old": False})
    h.backdate(job.id, 1, datetime(2000, 1, 1, tzinfo=UTC))
    # The cutoff only reaches the back-dated row, so a shared database loses nothing else.
    assert h.events.prune(datetime(2000, 6, 1, tzinfo=UTC)) == 1
    assert [e.seq for e in h.events.after(job.id, 0)] == [2]


def test_for_session(h: Harness) -> None:
    job = h.add()
    assert h.jobs.for_session(USER, job.session_id).id == job.id  # type: ignore[union-attr,arg-type]
    assert h.jobs.for_session(OTHER, job.session_id) is None  # type: ignore[arg-type]
