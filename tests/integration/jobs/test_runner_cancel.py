"""JobRunner stops: the cooperative watcher, a hard abort, and a shutdown."""

import asyncio
import time

import pytest

from app.adapters.clock import SystemClock
from app.pipeline.runner import JobRunner
from app.services.job_cancel import request_cancel
from tests.fakes.fake_auth import USER_A
from tests.integration.jobs.cancel_world import claim, new_world, start_job
from tests.integration.jobs.runner_world import PRICE, draft, events, script, start, world
from tests.pipeline.scripted_gateway import Hang


def test_cancel_latency_under_2s():
    backend, c = world(script(jd_extract=[Hang(30)]), clock=SystemClock())
    job = start(c)

    async def main() -> float:
        run = asyncio.create_task(JobRunner(c).run(job.id, "generate", 1))
        await asyncio.sleep(1.0)
        flagged = time.monotonic()
        now = backend.clock.now()
        assert backend.jobs.request_cancel(USER_A, job.id, now) is not None
        await c.bus.set_cancel(job.id, 60)
        await asyncio.wait_for(run, timeout=10)
        return time.monotonic() - flagged

    elapsed = asyncio.run(main())
    assert elapsed <= 2.0
    row = backend.jobs.rows[job.id]
    assert row.status == "cancelled"
    assert backend.sessions.raw(job.session_id)["status"] == "cancelled"
    assert backend.credits.balance(USER_A) == (100, 0)  # stopped during analysis: nothing kept
    assert events(backend, job)[-1].type == "cancelled"


def test_hard_abort_of_a_cancelling_job_confirms_the_cancel():
    backend, c = world(script(jd_extract=[Hang(30)]))
    job = start(c)

    async def main() -> None:
        run = asyncio.create_task(JobRunner(c, cooperative_cancel=False).run(job.id, "generate", 1))
        await asyncio.sleep(0.3)
        backend.jobs.request_cancel(USER_A, job.id, backend.clock.now())
        run.cancel()  # Arq's abort
        with pytest.raises(asyncio.CancelledError):
            await run

    asyncio.run(main())
    assert backend.jobs.rows[job.id].status == "cancelled"
    assert backend.credits.balance(USER_A) == (100, 0)


def test_shutdown_abort_leaves_a_running_job_to_the_reaper():
    backend, c = world(script(jd_extract=[Hang(30)]))
    job = start(c)

    async def main() -> None:
        run = asyncio.create_task(JobRunner(c).run(job.id, "generate", 1))
        await asyncio.sleep(0.3)
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run

    asyncio.run(main())
    assert backend.jobs.rows[job.id].status == "running"
    assert backend.credits.balance(USER_A) == (100, PRICE)


def test_stop_pressed_as_the_run_pauses_cancels_it():
    backend, c = world(script(questions=True))
    job = start(c)
    real = backend.jobs.transition

    def cancel_first(job_id, event, now, **fields):
        if event == "pause":  # the stop lands between the interrupt and the pause write
            real(job_id, "cancel", now, cancel_requested_at=now)
        return real(job_id, event, now, **fields)

    backend.jobs.transition = cancel_first  # type: ignore[method-assign]
    asyncio.run(JobRunner(c, cooperative_cancel=False).run(job.id, "generate", 1))
    assert backend.jobs.rows[job.id].status == "cancelled"
    assert backend.sessions.raw(job.session_id)["status"] == "cancelled"
    assert backend.credits.balance(USER_A) == (98, 0)  # analysed: the analysis fee


def test_db_error_during_abort_keeps_the_cancelled_error():
    backend, c = world(script(jd_extract=[Hang(30)]))
    job = start(c)

    def down(job_id):
        raise RuntimeError("postgres down")

    async def main() -> None:
        run = asyncio.create_task(JobRunner(c, cooperative_cancel=False).run(job.id, "generate", 1))
        await asyncio.sleep(0.3)
        backend.jobs.get_any = down  # type: ignore[method-assign]
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run
        assert run.cancelled()

    asyncio.run(main())
    assert backend.jobs.rows[job.id].status == "running"  # the reaper's to finish


def test_worker_crash_resumes_from_the_checkpoint():
    backend, c = world(script(rewrite=[Hang(30), draft(), draft()]))
    job = start(c)
    settles: list[str] = []
    real = backend.credit_ops.settle

    def spy(reservation_id, capture, idem):
        real(reservation_id, capture, idem)
        settles.append(reservation_id)

    backend.credit_ops.settle = spy  # type: ignore[method-assign]

    async def crash() -> None:  # the worker dies mid-rewrite: the graph stops, the row stays
        run = asyncio.create_task(JobRunner(c).run(job.id, "generate", 1))
        await asyncio.sleep(0.3)
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run

    asyncio.run(crash())
    assert c.pipeline.has_checkpoint(job.session_id)
    now = backend.clock.now()
    requeued = backend.jobs.transition(job.id, "requeue", now)  # what the reaper does
    assert requeued is not None
    seq = requeued.enqueue_seq
    # jd_extract has no second scripted reply: a fresh arun would fail, acontinue must be used.
    asyncio.run(JobRunner(c).run(job.id, "generate", seq))
    row = backend.jobs.rows[job.id]
    assert (row.status, row.attempt) == ("succeeded", 2)
    assert len(backend.credit_ops.reservations) == 1 and len(settles) == 1
    assert backend.credits.balance(USER_A) == (100 - PRICE, 0)


def test_resume_without_a_checkpoint_fails_and_refunds():
    backend, c = world(script())
    job = start(c)
    asyncio.run(JobRunner(c).run(job.id, "resume", 1))
    row = backend.jobs.rows[job.id]
    assert (row.status, row.error_code) == ("failed", "CHECKPOINT_LOST")
    assert backend.credits.balance(USER_A) == (100, 0)
    assert [e.type for e in events(backend, job)] == ["error"]  # no analysis ran


def test_the_hard_stop_is_queued_before_the_event_is_stored():
    """Its grace counts from the click, and a slow or lost event write must not hold it up."""
    backend, c = new_world()
    job = claim(backend, c, start_job(c))
    seen: list[list[str]] = []
    real = backend.queue.enqueue

    async def spy(task, job_id, *, enqueue_seq, defer_s=0):
        seen.append([e.type for e in events(backend, job)])
        return await real(task, job_id, enqueue_seq=enqueue_seq, defer_s=defer_s)

    backend.queue.enqueue = spy  # type: ignore[method-assign]
    assert asyncio.run(request_cancel(c, USER_A, job.id)).accepted
    assert seen == [[]]
    assert [e.type for e in events(backend, job)] == ["cancelling"]
