"""A worker that lost its heartbeats for 90 s and came back: the reaper has replaced its run.

The old run may still be working; it must neither end, pause nor keep alive the job that a new
run (a new enqueue_seq) now owns.
"""

import asyncio

from app.domain.cv.universal_cv import UniversalCVStructured
from app.pipeline.runner import JobRunner
from app.ports.jobs import JobRow
from app.services.job_import import start_import
from app.workers.reaper import reap
from app.workers.supervise import supervised
from app.workers.tasks.import_profile import _run
from tests.fakes.fake_auth import USER_A
from tests.integration.jobs.cancel_world import astart_job, claim, ledger, start_job
from tests.integration.jobs.reaper_world import job_row, reaper_world, session_of
from tests.integration.jobs.runner_world import draft, events, script
from tests.pipeline.scripted_gateway import Hang

CV = "Engineer. " * 20


async def _until(predicate) -> None:
    async with asyncio.timeout(10):
        while not predicate():
            await asyncio.sleep(0.01)


def _replaced(backend, c, job: JobRow) -> JobRow:
    """The reaper gave the job up as stale and another worker claimed it."""
    now = backend.clock.now()
    assert backend.jobs.transition(job.id, "requeue", now) is not None
    seq = backend.jobs.reenqueue(job.id, job.enqueue_seq, now)
    row = backend.jobs.claim(job.id, seq, now)
    assert row is not None
    return row


def test_the_new_run_finishes_once_and_the_old_one_changes_nothing():
    # The first rewrite hangs, then breaks: the old run ends in an error after the new one won.
    backend, c = reaper_world(script(rewrite=[Hang(1.5), draft(), draft()]))

    async def main() -> JobRow:
        job = await astart_job(c)
        old = asyncio.create_task(JobRunner(c).run(job.id, "generate", 1))
        await _until(lambda: job_row(backend, job).refund_progress == "rewrite_started")
        backend.clock.advance(91)
        assert (await reap({"c": c, "reaper_seen": set()})).counts == {"requeued": 1}
        await JobRunner(c).run(job.id, "generate", 2)
        assert job_row(backend, job).status == "succeeded" and not old.done()
        await old
        return job

    job = asyncio.run(main())
    row = job_row(backend, job)
    assert (row.status, row.error_code, row.enqueue_seq) == ("succeeded", None, 2)
    assert session_of(backend, job)["status"] == "succeeded"
    assert [k for k, _, _ in ledger(backend, job)] == ["reserve", "capture"]
    assert backend.credits.balance(USER_A) == (92, 0)
    ends = [e.type for e in events(backend, job) if e.type in ("done", "error", "cancelled")]
    assert ends == ["done"]


def test_an_old_run_that_breaks_first_leaves_the_new_one_running():
    backend, c = reaper_world(script(rewrite=[Hang(0.5)]))

    async def main() -> JobRow:
        job = await astart_job(c)
        old = asyncio.create_task(JobRunner(c).run(job.id, "generate", 1))
        await _until(lambda: job_row(backend, job).refund_progress == "rewrite_started")
        new = _replaced(backend, c, job_row(backend, job))
        await old
        row = job_row(backend, job)
        assert (row.status, row.enqueue_seq, row.attempt) == ("running", new.enqueue_seq, 2)
        assert row.error_code is None
        return job

    job = asyncio.run(main())
    assert backend.credits.balance(USER_A) == (100, 8)
    assert "error" not in [e.type for e in events(backend, job)]


def test_an_old_run_aborted_while_the_new_one_is_stopping_leaves_the_stop_to_it():
    backend, c = reaper_world()
    old = claim(backend, c, start_job(c), "analysed")
    _replaced(backend, c, old)
    backend.jobs.request_cancel(USER_A, old.id, backend.clock.now())

    async def main() -> None:
        run = asyncio.create_task(supervised(c, old, lambda _: asyncio.sleep(30)))
        await asyncio.sleep(0.05)
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)

    asyncio.run(main())
    assert job_row(backend, old).status == "cancelling"
    assert backend.credits.balance(USER_A) == (100, 8)


def test_an_old_heartbeat_does_not_keep_the_new_run_alive():
    backend, c = reaper_world()
    old = claim(backend, c, start_job(c))
    new = _replaced(backend, c, old)
    backend.clock.advance(60)
    assert backend.jobs.heartbeat(old.id, old.enqueue_seq, backend.clock.now()) is False
    assert job_row(backend, old).heartbeat_at == new.heartbeat_at
    assert backend.jobs.heartbeat(old.id, new.enqueue_seq, backend.clock.now()) is True


def test_an_old_import_run_does_not_end_the_new_one():
    backend, c = reaper_world()
    profile = UniversalCVStructured(domain="tech", professional_summary="Engineer.")
    backend.llm.push("profile_import", Hang(0.3), profile)

    async def main() -> str:
        job_id = await start_import(c, USER_A, CV, None)
        old = asyncio.create_task(_run(c, job_id, 1))
        await _until(lambda: backend.llm.requests)
        new = _replaced(backend, c, backend.jobs.rows[job_id])
        await old  # breaks: INTERNAL
        assert backend.jobs.rows[job_id] == new
        return job_id

    job_id = asyncio.run(main())
    assert [e.type for e in backend.job_events.after(job_id, 0)] == []
