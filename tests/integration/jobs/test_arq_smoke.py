"""In-process smoke on real Redis (M6_REDIS_URL, scratch db 15): the Arq worker claims a
fake-LLM generate job enqueued through ArqQueue and runs it to `succeeded`; a Stop of a hanging
one lands through the worker. The worker is stopped with task.cancel() + gather (never
worker.close(), which needs SIGUSR1 and fails on Windows)."""

import asyncio
import time
import uuid

from arq.worker import Worker, func

from app.adapters.queue.arq_queue import ArqQueue
from app.config.queue_settings import RedisSettings
from app.pipeline.runner import JobRunner
from app.services import job_cancel
from app.services.job_import import start_import
from app.workers.run_gate import RunGate
from app.workers.worker import worker_kwargs
from tests.contract.ports_env import needs_redis, scratch_url
from tests.fakes.fake_auth import USER_A
from tests.integration.jobs.cancel_world import astart_job, new_world
from tests.integration.jobs.runner_world import script
from tests.pipeline.scripted_gateway import Hang

pytestmark = needs_redis


def _arq_world(steps, **overrides):
    url = scratch_url()
    name = f"m6smoke:{uuid.uuid4().hex[:8]}"
    backend, c = new_world(steps)
    c._queue = ArqQueue(url, queue_name=name)  # noqa: SLF001 - point the world at Redis
    settings = c.settings.model_copy(update={"redis": RedisSettings(url=url)})
    kw = worker_kwargs(settings, queue_name=name)  # the real functions, limits and Redis pool
    kw.update(
        on_startup=None,
        on_shutdown=None,
        ctx={"c": c, "gate": RunGate(settings.queue.max_jobs)},
        poll_delay=0.1,
        handle_signals=False,
        **overrides,
    )
    # Built inside the running loop: Arq's Worker binds the current loop in __init__.
    return backend, c, lambda: Worker(**kw)


async def _until(predicate, timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    while not predicate():
        assert time.monotonic() < deadline, f"timed out: {predicate.__doc__ or ''}"
        await asyncio.sleep(0.05)


async def _stop(task: asyncio.Task, c) -> None:
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await c.queue.aclose()


def test_arq_worker_runs_a_generate_job_to_succeeded():
    backend, c, worker = _arq_world(script())

    async def main() -> None:
        task = asyncio.create_task(worker().async_run())
        try:
            job = await astart_job(c)  # enqueues "generate" on Arq
            await _until(lambda: backend.jobs.rows[job.id].status == "succeeded", 30)
        finally:
            await _stop(task, c)

    asyncio.run(main())
    assert backend.credits.balance(USER_A) == (92, 0)


def test_arq_stop_of_a_hanging_job_lands():
    backend, c, worker = _arq_world(script(rewrite=[Hang(60)]))

    async def main() -> None:
        task = asyncio.create_task(worker().async_run())
        try:
            job = await astart_job(c)
            await _until(lambda: backend.jobs.rows[job.id].refund_progress == "rewrite_started", 30)
            await job_cancel.request_cancel(c, USER_A, job.id)
            await _until(lambda: backend.jobs.rows[job.id].status == "cancelled", 10)
        finally:
            await _stop(task, c)

    asyncio.run(main())


def test_arq_abort_lands_a_stop_the_worker_ignores():
    """No cancel watcher: enforce_cancel's Arq abort cancels the delivery and the runner's
    CancelledError path ends the job cancelled (rewrite started: 4 of 8 kept)."""

    async def deaf_generate(ctx, job_id: str, enqueue_seq: int) -> None:
        await JobRunner(ctx["c"], cooperative_cancel=False).run(job_id, "generate", enqueue_seq)

    backend, c, worker = _arq_world(
        script(rewrite=[Hang(60)]), functions=[func(deaf_generate, name="generate")]
    )

    async def main() -> None:
        task = asyncio.create_task(worker().async_run())
        try:
            job = await astart_job(c)
            await _until(lambda: backend.jobs.rows[job.id].refund_progress == "rewrite_started", 30)
            await job_cancel.request_cancel(c, USER_A, job.id)
            await asyncio.sleep(1.5)
            assert backend.jobs.rows[job.id].status == "cancelling"  # nobody listened
            await job_cancel.enforce_cancel(c, job.id)  # what the deferred task does at +30s
            await _until(lambda: backend.jobs.rows[job.id].status == "cancelled", 10)
        finally:
            await _stop(task, c)

    asyncio.run(main())
    assert backend.credits.balance(USER_A) == (96, 0)


def test_arq_full_run_slots_leave_one_for_enforce_cancel(monkeypatch):
    """Two hanging runs and two waiting ones: enforce_cancel still runs (so would the reaper),
    and a waiting run, put back by the gate, starts once a slot is free."""
    enforced: list[str] = []

    async def record(c, job_id: str) -> None:
        enforced.append(job_id)

    monkeypatch.setattr(job_cancel, "enforce_cancel", record)
    backend, c, worker = _arq_world(script())
    backend.llm.push("profile_import", *[Hang(60)] * 4)

    def running() -> list[str]:
        return [j.id for j in backend.jobs.rows.values() if j.status == "running"]

    async def main() -> None:
        task = asyncio.create_task(worker().async_run())
        try:
            for _ in range(4):
                await start_import(c, USER_A, "Engineer. " * 20, None)
            await _until(lambda: len(backend.llm.requests) == 2, 30)
            await c.queue.enqueue("enforce_cancel", "probe", enqueue_seq=1)
            await _until(lambda: enforced == ["probe"], 5)
            assert len(running()) == 2 and len(backend.llm.requests) == 2
            await job_cancel.request_cancel(c, USER_A, running()[0])
            await _until(lambda: len(backend.llm.requests) == 3, 10)
            assert len(running()) == 2
        finally:
            await _stop(task, c)

    asyncio.run(main())
