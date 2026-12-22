"""graceful_shutdown, called directly (Windows sends the worker no signal)."""

import asyncio
from dataclasses import replace

from app.domain.cv.universal_cv import UniversalCVStructured
from app.ports.queue import QueueUnavailable
from app.services.job_cancel import request_cancel
from app.services.job_import import start_import
from app.workers.run_gate import RunGate
from app.workers.shutdown import graceful_shutdown
from app.workers.tasks.generate import generate
from app.workers.tasks.import_profile import import_profile
from tests.fakes.backend import FakeBackend
from tests.fakes.fake_auth import USER_A
from tests.fakes.job_worker import run_due
from tests.integration.jobs.cancel_world import astart_job, new_world
from tests.integration.jobs.runner_world import draft, script
from tests.pipeline.scripted_gateway import Hang


def _worker(c) -> dict:
    return {"c": c, "gate": RunGate(c.settings.queue.max_jobs)}


async def _until(predicate) -> None:
    async with asyncio.timeout(10):
        while not predicate():
            await asyncio.sleep(0.01)


def _events(backend: FakeBackend, job_id: str) -> list[str]:
    return [e.type for e in backend.job_events.after(job_id, 0)]


def test_shutdown_requeues_without_attempt():
    backend, c = new_world(script(rewrite=[Hang(60), draft(), draft()]))

    async def main() -> None:
        ctx = _worker(c)
        job = await astart_job(c)
        run = asyncio.create_task(generate(ctx, job.id, 1))
        row = lambda: backend.jobs.rows[job.id]  # noqa: E731
        await _until(lambda: row().refund_progress == "rewrite_started")
        assert (row().status, row().attempt) == ("running", 1)

        assert await graceful_shutdown(ctx, grace_s=0.05) == 1
        assert run.cancelled()  # stopped before the next worker can start
        assert (row().status, row().attempt, row().enqueue_seq) == ("queued", 0, 2)
        assert await c.queue.exists(f"{job.id}:2")
        assert _events(backend, job.id)[-1] == "warning"  # reconnecting
        assert backend.credits.balance(USER_A) == (100, 8)  # still held, nothing settled

        await run_due(c)  # the next worker resumes from the checkpoint
        assert (row().status, row().attempt) == ("succeeded", 1)
        assert _events(backend, job.id).count("done") == 1

    asyncio.run(main())
    assert backend.credits.balance(USER_A) == (92, 0)


def test_shutdown_lets_fast_job_finish():
    backend, c = new_world()

    async def main() -> None:
        ctx = _worker(c)
        job = await astart_job(c)
        run = asyncio.create_task(generate(ctx, job.id, 1))
        await _until(lambda: backend.jobs.rows[job.id].status == "running")
        assert await graceful_shutdown(ctx, grace_s=20) == 0
        assert run.done() and not run.cancelled()
        row = backend.jobs.rows[job.id]
        assert (row.status, row.attempt, row.enqueue_seq) == ("succeeded", 1, 1)

    asyncio.run(main())
    assert backend.credits.balance(USER_A) == (92, 0)


def test_shutdown_requeues_what_arq_already_cancelled():
    """On a signal Arq drains and cancels the runs itself, then calls on_shutdown."""
    backend, c = new_world()
    backend.llm.push(
        "profile_import",
        Hang(60),
        UniversalCVStructured(domain="tech", professional_summary="Engineer."),
    )

    async def main() -> None:
        ctx = _worker(c)
        job_id = await start_import(c, USER_A, "Engineer. " * 20, None)
        run = asyncio.create_task(import_profile(ctx, job_id, 1))
        await _until(lambda: backend.llm.requests)
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
        assert backend.jobs.rows[job_id].status == "running"
        assert await graceful_shutdown(ctx, grace_s=0.05) == 1
        row = backend.jobs.rows[job_id]
        assert (row.status, row.attempt, row.enqueue_seq) == ("queued", 0, 2)
        assert row.input is not None  # the next worker still needs the text
        await run_due(c)
        assert backend.jobs.rows[job_id].status == "succeeded"

    asyncio.run(main())


def test_draining_worker_claims_nothing():
    backend, c = new_world()

    async def main() -> None:
        ctx = _worker(c)
        assert await graceful_shutdown(ctx, grace_s=0.05) == 0
        job = await astart_job(c)
        await generate(ctx, job.id, 1)
        row = backend.jobs.rows[job.id]
        assert (row.status, row.attempt, row.enqueue_seq) == ("queued", 0, 1)

    asyncio.run(main())


def test_shutdown_leaves_a_job_taken_over_since():
    """Arq's timeout interrupted the run and the reaper has re-queued it: not ours any more."""
    backend, c = new_world(script(rewrite=[Hang(60)]))

    async def main() -> None:
        ctx = _worker(c)
        job = await astart_job(c)
        run = asyncio.create_task(generate(ctx, job.id, 1))
        await _until(lambda: backend.jobs.rows[job.id].refund_progress == "rewrite_started")
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
        now = c.job_clock.now()
        backend.jobs.transition(job.id, "requeue", now)
        other = backend.jobs.claim(job.id, 2, now)  # another worker runs it now
        assert await graceful_shutdown(ctx, grace_s=0.05) == 0
        assert backend.jobs.rows[job.id] == other

    asyncio.run(main())


def test_shutdown_leaves_a_live_run_of_the_same_delivery():
    """Arq delivered the same seq again and another worker claimed it: the seq has not moved,
    but the claim is not this worker's."""
    backend, c = new_world(script(rewrite=[Hang(60)]))

    async def main() -> None:
        ctx = _worker(c)
        job = await astart_job(c)
        run = asyncio.create_task(generate(ctx, job.id, 1))
        await _until(lambda: backend.jobs.rows[job.id].refund_progress == "rewrite_started")
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
        backend.clock.advance(91)
        now = c.job_clock.now()
        # `requeue` always moves the seq, so this is put together by hand.
        row = backend.jobs.rows[job.id]
        backend.jobs.rows[job.id] = replace(row, status="queued")
        other = backend.jobs.claim(job.id, 1, now)
        assert other is not None
        assert await graceful_shutdown(ctx, grace_s=0.05) == 0
        assert backend.jobs.rows[job.id] == other

    asyncio.run(main())


def test_cut_off_runs_are_forgotten_once_their_job_moved_on():
    backend, c = new_world(script(rewrite=[Hang(60), draft(), draft()]))
    backend.llm.push("profile_import", Hang(60))

    async def cut_off(task, ctx, job_id: str, started) -> str:
        run = asyncio.create_task(task(ctx, job_id, 1))
        await _until(started)
        await asyncio.sleep(0.1)  # into the hanging call, so its scripted Hang is spent
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
        return job_id

    async def main() -> None:
        ctx = _worker(c)
        job, imported = await astart_job(c), await start_import(c, USER_A, "Engineer. " * 20, None)
        rewriting = lambda: backend.jobs.rows[job.id].refund_progress == "rewrite_started"  # noqa: E731
        moved = await cut_off(generate, ctx, job.id, rewriting)
        ours = await cut_off(import_profile, ctx, imported, lambda: backend.llm.requests)
        assert ctx["gate"].interrupted() == sorted([(moved, 1), (ours, 1)])
        now = c.job_clock.now()
        assert backend.jobs.transition(moved, "requeue", now).enqueue_seq == 2
        await generate(ctx, moved, 2)  # any run that ends brings the list up to date
        assert backend.jobs.rows[moved].status == "succeeded"
        assert ctx["gate"].interrupted() == [(ours, 1)]  # still running here: ours to hand over
        assert await graceful_shutdown(ctx, grace_s=0.05) == 1
        assert backend.jobs.rows[ours].status == "queued"

    asyncio.run(main())


def test_shutdown_honours_a_stop_and_survives_a_dead_queue():
    backend, c = new_world(script(rewrite=[Hang(60)]))

    async def main() -> None:
        ctx = _worker(c)
        job = await astart_job(c)
        run = asyncio.create_task(generate(ctx, job.id, 1))
        await _until(lambda: backend.jobs.rows[job.id].refund_progress == "rewrite_started")

        async def down(*args, **kwargs):
            raise QueueUnavailable("down")

        backend.queue.enqueue = down  # type: ignore[method-assign]
        await request_cancel(c, USER_A, job.id)
        await graceful_shutdown(ctx, grace_s=0)
        assert run.done()
        assert backend.jobs.rows[job.id].status == "cancelled"

    asyncio.run(main())
    assert backend.credits.balance(USER_A) == (96, 0)  # rewrite started: 4 of 8 kept


def test_shutdown_with_the_queue_down_leaves_the_job_queued_for_the_reaper():
    backend, c = new_world(script(rewrite=[Hang(60)]))

    async def main() -> None:
        ctx = _worker(c)
        job = await astart_job(c)
        asyncio.create_task(generate(ctx, job.id, 1))  # noqa: RUF006 - the gate tracks it
        await _until(lambda: backend.jobs.rows[job.id].refund_progress == "rewrite_started")

        async def down(*args, **kwargs):
            raise QueueUnavailable("down")

        backend.queue.enqueue = down  # type: ignore[method-assign]
        await graceful_shutdown(ctx, grace_s=0)
        row = backend.jobs.rows[job.id]
        assert (row.status, row.attempt) == ("queued", 0)

    asyncio.run(main())
