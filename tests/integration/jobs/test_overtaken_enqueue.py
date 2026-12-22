"""A start stalled between its commit and its enqueue, while the reaper delivered the job and a
worker claimed it: the live run keeps its seq (and so its result), and the start stands."""

import asyncio

from app.services.job_finish import finish_succeeded
from app.services.job_import import start_import
from tests.fakes.fake_auth import USER_A
from tests.integration.jobs.cancel_world import astart_job, ledger, new_world


def _overtake(backend) -> None:
    real = backend.queue.enqueue

    async def late(task, job_id, *, enqueue_seq, defer_s=0):
        now = backend.clock.now()
        seq = backend.jobs.reenqueue(job_id, enqueue_seq, now)
        assert backend.jobs.claim(job_id, seq, now) is not None
        arq_id = await real(task, job_id, enqueue_seq=enqueue_seq, defer_s=defer_s)
        assert backend.jobs.claim(job_id, enqueue_seq, now) is None  # the late one is stale
        return arq_id

    backend.queue.enqueue = late


def test_a_start_overtaken_by_the_reaper_stands():
    backend, c = new_world()
    _overtake(backend)

    async def main():
        job = await astart_job(c)  # does not raise
        assert (job.status, job.enqueue_seq) == ("running", 2)
        assert backend.credits.balance(USER_A) == (100, 8)
        assert await finish_succeeded(c, job, if_seq=2) is True
        return job

    job = asyncio.run(main())
    assert [k for k, _, _ in ledger(backend, job)] == ["reserve", "capture"]


def test_an_import_overtaken_by_the_reaper_stands():
    backend, c = new_world()
    _overtake(backend)
    job_id = asyncio.run(start_import(c, USER_A, "Engineer. " * 20, None))
    row = backend.jobs.rows[job_id]
    assert (row.status, row.enqueue_seq) == ("running", 2)
