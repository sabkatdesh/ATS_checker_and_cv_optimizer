import asyncio
import uuid
from datetime import timedelta
from typing import Any, get_args

import pytest
from arq.connections import RedisSettings as ArqRedisSettings
from arq.worker import Worker, func

from app.adapters.queue.arq_queue import ArqQueue
from app.adapters.queue.memory_queue import MemoryQueue
from app.ports.queue import JobQueue, QueueUnavailable, TaskName
from tests.contract.ports_env import DEAD_URL, KINDS, Closers, Env, needs_redis, scratch_url
from tests.fakes.frozen_clock import FrozenClock


@pytest.fixture(params=KINDS)
def env(request: pytest.FixtureRequest, closers: Closers) -> Env[JobQueue]:
    if request.param == "memory":
        clock = FrozenClock()

        def down() -> JobQueue:
            q = MemoryQueue(clock)
            q.down = True
            return q

        async def advance(seconds: float) -> None:
            clock.advance(seconds)

        return Env("memory", lambda: MemoryQueue(clock), down, advance)

    url = scratch_url()
    name = f"m6test:{uuid.uuid4().hex[:8]}"

    def make(dead: bool = False) -> JobQueue:
        q = ArqQueue(DEAD_URL if dead else url, queue_name=name)
        closers.append(q.aclose)
        return q

    async def advance(seconds: float) -> None:
        await asyncio.sleep(seconds)

    return Env("redis", make, lambda: make(dead=True), advance)


async def test_enqueue_returns_seq_id(env: Env[JobQueue]) -> None:
    q = env.make()
    assert await q.enqueue("generate", "job-1", enqueue_seq=3) == "job-1:3"
    assert await q.enqueue("enforce_cancel", "job-1", enqueue_seq=1, defer_s=30) == "cancel:job-1:1"


async def test_enqueue_same_id_twice_is_noop(env: Env[JobQueue]) -> None:
    q = env.make()
    first = await q.enqueue("generate", "job-1", enqueue_seq=1)
    assert await q.enqueue("generate", "job-1", enqueue_seq=1) == first
    assert await q.exists(first)
    # a re-enqueue with a higher seq is a different delivery
    assert await q.enqueue("generate", "job-1", enqueue_seq=2) == "job-1:2"


async def test_abort_unknown_false(env: Env[JobQueue]) -> None:
    assert await env.make().abort("nope:1", timeout_s=0.3) is False


async def test_exists_after_enqueue(env: Env[JobQueue]) -> None:
    q = env.make()
    assert not await q.exists("job-1:1")
    await q.enqueue("generate", "job-1", enqueue_seq=1)
    assert await q.exists("job-1:1")
    await q.enqueue("resume", "job-2", enqueue_seq=1, defer_s=3600)
    assert await q.exists("job-2:1")  # deferred still counts


async def test_ping_ok(env: Env[JobQueue]) -> None:
    await env.make().ping()


async def test_ping_down_raises_queue_unavailable(env: Env[JobQueue]) -> None:
    down = env.make_down()
    with pytest.raises(QueueUnavailable):
        await down.ping()
    with pytest.raises(QueueUnavailable):
        await down.enqueue("generate", "job-1", enqueue_seq=1)
    with pytest.raises(QueueUnavailable):
        await down.exists("job-1:1")


async def test_down_error_never_carries_the_url() -> None:
    q = ArqQueue(DEAD_URL)
    try:
        with pytest.raises(QueueUnavailable) as info:
            await q.ping()
    finally:
        await q.aclose()
    assert "127.0.0.1" not in str(info.value)


# --- what goes to Redis: ids only --------------------------------------------------------------

ALL_TASKS = get_args(TaskName)


@pytest.mark.parametrize("task", ALL_TASKS)
@pytest.mark.parametrize("defer_s", [0, 30])
async def test_a_delivery_carries_only_the_job_id_and_seq(task: TaskName, defer_s: float) -> None:
    """No CV, JD or answer may ever reach Redis: the worker reads them from Postgres."""
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    class Recorder:
        async def enqueue_job(self, *args: Any, **kwargs: Any) -> None:
            calls.append((args, kwargs))

    q = ArqQueue(DEAD_URL)
    await q.aclose()
    q._redis = Recorder()  # type: ignore[assignment]  # noqa: SLF001 - records the call
    arq_id = await q.enqueue(task, "job-1", enqueue_seq=7, defer_s=defer_s)
    ((args, kwargs),) = calls
    assert args == (task, "job-1", 7)
    # Every keyword is one of Arq's own controls; any other would be stored as a job argument.
    assert kwargs == {
        "_job_id": arq_id,
        "_queue_name": "arq:queue",
        "_defer_by": timedelta(seconds=defer_s) if defer_s else None,
    }


@needs_redis
async def test_the_stored_delivery_holds_only_the_job_id_and_seq(closers: Closers) -> None:
    name = f"m6test:{uuid.uuid4().hex[:8]}"
    q = ArqQueue(scratch_url(), queue_name=name)
    closers.append(q.aclose)
    for task in ALL_TASKS:
        await q.enqueue(task, f"job-{task}", enqueue_seq=7)
    stored = await q._redis.queued_jobs(queue_name=name)  # noqa: SLF001 - what Redis holds
    assert {s.function: (tuple(s.args), s.kwargs) for s in stored} == {
        task: ((f"job-{task}", 7), {}) for task in ALL_TASKS
    }


# --- memory-only: run_until_idle and the injected clock ---------------------------------------


async def test_memory_runs_each_task_once_and_honours_defer() -> None:
    clock = FrozenClock()
    q = MemoryQueue(clock)
    ran: list[tuple[str, str, int]] = []

    async def handler(ctx: dict[str, Any], job_id: str, enqueue_seq: int) -> None:
        ran.append((ctx["job_id"], job_id, enqueue_seq))

    handlers = {"generate": handler, "enforce_cancel": handler}
    await q.enqueue("generate", "j1", enqueue_seq=1)
    await q.enqueue("generate", "j1", enqueue_seq=1)  # duplicate
    await q.enqueue("enforce_cancel", "j1", enqueue_seq=1, defer_s=30)
    await q.run_until_idle(handlers)
    assert ran == [("j1:1", "j1", 1)]
    assert await q.exists("cancel:j1:1")
    clock.advance(29)
    await q.run_until_idle(handlers)
    assert len(ran) == 1
    clock.advance(1)
    await q.run_until_idle(handlers)
    assert ran[-1] == ("cancel:j1:1", "j1", 1)
    assert not await q.exists("cancel:j1:1")


async def test_memory_abort_queued_removes_it() -> None:
    q = MemoryQueue(FrozenClock())
    ran: list[str] = []

    async def handler(ctx: dict[str, Any], job_id: str, enqueue_seq: int) -> None:
        ran.append(job_id)

    await q.enqueue("generate", "j1", enqueue_seq=1)
    assert await q.abort("j1:1") is True
    assert await q.abort("j1:1") is False
    await q.run_until_idle({"generate": handler})
    assert ran == []


# --- redis-only: Arq really cancels a running task -------------------------------------------


@needs_redis
async def test_arq_abort_cancels_running_task(closers: Closers) -> None:
    url = scratch_url()
    name = f"m6test:{uuid.uuid4().hex[:8]}"
    q = ArqQueue(url, queue_name=name)
    closers.append(q.aclose)
    marks: dict[str, bool] = {}

    async def generate(ctx: dict[str, Any], job_id: str, enqueue_seq: int) -> None:
        marks["started"] = True
        marks["seq_ok"] = enqueue_seq == 1
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            marks["cancelled"] = True
            raise

    worker = Worker(
        functions=[func(generate, name="generate")],
        redis_settings=ArqRedisSettings.from_dsn(url.get_secret_value()),
        queue_name=name,
        poll_delay=0.2,
        allow_abort_jobs=True,
        handle_signals=False,  # Windows: no signals; and never worker.close() (SIGUSR1)
    )
    task = asyncio.create_task(worker.async_run())
    try:
        arq_id = await q.enqueue("generate", "job-1", enqueue_seq=1)
        for _ in range(100):
            if marks.get("started"):
                break
            await asyncio.sleep(0.1)
        assert marks.get("started"), "task never started"
        assert marks.get("seq_ok"), "the worker did not get the enqueue_seq"
        assert await q.exists(arq_id)
        assert await q.abort(arq_id, timeout_s=5) is True
        assert marks.get("cancelled") is True
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
