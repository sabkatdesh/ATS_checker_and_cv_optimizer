"""Helpers for the reaper tests: real paused or crashed runs, and `reap` on a frozen clock."""

import asyncio
import uuid
from datetime import datetime, timedelta

import pytest

from app.container import Container
from app.pipeline.runner import JobRunner
from app.ports.clock import Clock
from app.ports.credits import NewSession, StuckHold
from app.ports.jobs import JobRow
from app.services.job_start import start_generation
from app.workers.reaper import ReapReport, reap
from tests.fakes.backend import FakeBackend
from tests.fakes.fake_auth import USER_A
from tests.fakes.job_worker import run_due
from tests.integration.jobs.cancel_world import new_world, start_job
from tests.integration.jobs.runner_world import script
from tests.pipeline.helpers import persona_jd_text

HOUR = 3600
LETTER_PRICE = 13  # standard tier 8 + cover letter 5


class MemoryLedgerAudit:
    """The reaper's view of holds without a job; the SQL is tested on Postgres."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._stuck: list[tuple[StuckHold, datetime]] = []

    def add(self, *holds: StuckHold) -> None:
        """Holds of sessions that ended (or are gone) as of now."""
        self._stuck += [(hold, self._clock.now()) for hold in holds]

    def balance_drift(self) -> list:
        return []

    def stuck_holds(self, older_than_s: int = 300) -> list[StuckHold]:
        before = self._clock.now() - timedelta(seconds=older_than_s)
        return [hold for hold, since in self._stuck if since < before]


def reaper_world(steps=None) -> tuple[FakeBackend, Container]:
    backend, c = new_world(steps)
    c._ledger_audit = MemoryLedgerAudit(backend.clock)  # noqa: SLF001 - no constructor override exists
    backend.jobs.has_checkpoint = c.pipeline.has_checkpoint
    return backend, c


def reap_once(c: Container, seen: set[str] | None = None) -> ReapReport:
    return asyncio.run(reap({"c": c, "reaper_seen": seen if seen is not None else set()}))


def work(c: Container) -> None:
    asyncio.run(run_due(c))


def job_row(backend: FakeBackend, job: JobRow) -> JobRow:
    return backend.jobs.rows[job.id]


def session_of(backend: FakeBackend, job: JobRow) -> dict:
    assert job.session_id is not None
    return backend.sessions.raw(job.session_id)


def queued_task(backend: FakeBackend, job: JobRow) -> str | None:
    """The task of the job's live delivery, None when nothing is queued for it."""
    entry = backend.queue._entries.get(  # noqa: SLF001 - test world
        f"{job.id}:{job_row(backend, job).enqueue_seq}"
    )
    return entry.task if entry is not None and entry.state == "queued" else None


def lose_delivery(backend: FakeBackend, job: JobRow) -> None:
    """Redis was flushed: the delivery is gone, the row still says queued."""
    backend.queue._entries.clear()  # noqa: SLF001 - test world


def paused_at_questions() -> tuple[FakeBackend, Container, JobRow]:
    backend, c = reaper_world(script(questions=True))
    job = start_job(c)
    work(c)
    assert job_row(backend, job).status == "awaiting_input"
    return backend, c, job


def paused_at_letter() -> tuple[FakeBackend, Container, JobRow]:
    """A finished rewrite waiting for the letter's tone and length (a hold of 13)."""
    backend, c = reaper_world(script())
    sid = str(uuid.uuid4())
    new = NewSession(
        user_id=USER_A,
        session_id=sid,
        jd_text=persona_jd_text(),
        source_cv={},
        options={"cover_letter": True},
        template_id="classic",
        paid_tier="standard",
        price_credits=LETTER_PRICE,
    )
    started = asyncio.run(start_generation(c, USER_A, new, LETTER_PRICE, f"key-{sid}"))
    work(c)
    job = backend.jobs.rows[started.job_id]
    assert job.status == "awaiting_input"
    assert backend.sessions.raw(sid)["awaiting_kind"] == "cover_letter_options"
    return backend, c, job


def crash(backend: FakeBackend, c: Container, job: JobRow, task: str = "generate") -> None:
    """The worker dies in the (hanging) rewrite: the graph stops, the row stays `running`."""
    seq = job_row(backend, job).enqueue_seq
    backend.queue._entries[f"{job.id}:{seq}"].state = "done"  # noqa: SLF001 - dequeued

    async def main() -> None:
        run = asyncio.create_task(JobRunner(c).run(job.id, task, seq))  # type: ignore[arg-type]
        for _ in range(500):
            if job_row(backend, job).refund_progress == "rewrite_started":
                break
            await asyncio.sleep(0.02)
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run

    asyncio.run(main())
    row = job_row(backend, job)
    assert (row.status, row.refund_progress) == ("running", "rewrite_started")
