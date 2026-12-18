"""JobRunner stops: the cooperative watcher, a hard abort, and a shutdown."""

import asyncio
import time

import pytest

from app.adapters.clock import SystemClock
from app.pipeline.runner import JobRunner
from tests.fakes.fake_auth import USER_A
from tests.integration.jobs.runner_world import PRICE, events, script, start, world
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
