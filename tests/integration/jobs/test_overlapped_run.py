"""A worker that lost its heartbeats for 90 s and came back: the reaper has replaced its run.

The old run may still be working; it must neither end, pause nor keep alive the job that a new
run (a new enqueue_seq) now owns.
"""

import asyncio
import time

from structlog.testing import capture_logs

from app.domain.cv.universal_cv import UniversalCVStructured
from app.pipeline.runner import JobRunner
from app.ports.jobs import JobRow
from app.services.job_finish import finish_failed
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
    queued = backend.jobs.transition(job.id, "requeue", now)
    assert queued is not None
    row = backend.jobs.claim(job.id, queued.enqueue_seq, now)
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


def _fast_beats(c) -> None:
    c.settings.queue.heartbeat_s = 0.02


def test_a_replaced_run_stops_at_its_next_beat():
    """No more LLM calls for a job another run owns, and nothing ended or settled."""
    backend, c = reaper_world(script(rewrite=[Hang(60)]))
    _fast_beats(c)

    async def main() -> JobRow:
        job = await astart_job(c)
        old = asyncio.create_task(JobRunner(c).run(job.id, "generate", 1))
        await _until(lambda: job_row(backend, job).refund_progress == "rewrite_started")
        new = _replaced(backend, c, job_row(backend, job))
        with capture_logs() as logs:
            async with asyncio.timeout(5):  # the hanging call would take 60 s
                await old  # returns: no exception for Arq to record
        assert [e["job_id"] for e in logs if e["event"] == "job.run_lost"] == [job.id]
        row = job_row(backend, job)
        assert (row.status, row.enqueue_seq) == ("running", new.enqueue_seq)
        return job

    job = asyncio.run(main())
    assert backend.credits.balance(USER_A) == (100, 8)
    assert [k for k, _, _ in ledger(backend, job)] == ["reserve"]
    assert not {"error", "cancelled", "done"} & {e.type for e in events(backend, job)}


def test_a_run_whose_job_was_ended_elsewhere_stops_without_a_second_settlement():
    backend, c = reaper_world(script(rewrite=[Hang(60)]))
    _fast_beats(c)

    async def main() -> JobRow:
        job = await astart_job(c)
        run = asyncio.create_task(JobRunner(c).run(job.id, "generate", 1))
        await _until(lambda: job_row(backend, job).refund_progress == "rewrite_started")
        assert await finish_failed(c, job_row(backend, job), "WORKER_LOST")
        async with asyncio.timeout(5):
            await run
        return job

    job = asyncio.run(main())
    assert job_row(backend, job).error_code == "WORKER_LOST"
    assert [k for k, _, _ in ledger(backend, job)] == ["reserve", "release"]
    assert [e.type for e in events(backend, job)].count("error") == 1


def test_a_beat_after_the_runs_own_finish_does_not_cut_the_settlement_off():
    """The job is terminal as soon as the run's CAS wins, and the settlement comes after it."""
    backend, c = reaper_world()
    _fast_beats(c)
    real = backend.credit_ops.settle

    def slow(*args, **kwargs):
        time.sleep(0.3)  # many beats
        return real(*args, **kwargs)

    backend.credit_ops.settle = slow

    async def main() -> JobRow:
        job = await astart_job(c)
        await JobRunner(c).run(job.id, "generate", 1)
        return job

    job = asyncio.run(main())
    assert job_row(backend, job).status == "succeeded"
    assert [k for k, _, _ in ledger(backend, job)] == ["reserve", "capture"]
    assert [e.type for e in events(backend, job)][-1] == "done"


def test_a_replaced_import_stops_at_its_next_beat():
    backend, c = reaper_world()
    _fast_beats(c)
    backend.llm.push("profile_import", Hang(60))

    async def main() -> None:
        job_id = await start_import(c, USER_A, CV, None)
        old = asyncio.create_task(_run(c, job_id, 1))
        await _until(lambda: backend.llm.requests)
        new = _replaced(backend, c, backend.jobs.rows[job_id])
        async with asyncio.timeout(5):
            await old
        assert backend.jobs.rows[job_id] == new

    asyncio.run(main())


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
