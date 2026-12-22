"""SSE edges: a job that ends without a terminal event, the grace re-read, a lost bus, a full
buffer, and a replay longer than one page."""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace

from app.container import Container
from app.ports.progress import BusUnavailable, WireEvent
from tests.integration.jobs.test_sse import (
    DONE,
    _nosleep,
    collect,
    ids,
    prog,
    put,
    settle,
    stream,
    world,
)


def test_sse_closes_when_job_ends_without_terminal_event():
    backend, c, job = world()

    async def go() -> list[str]:
        await put(c, job, 1)
        task = asyncio.ensure_future(collect(stream(c, job, sleep=_nosleep)))
        await settle()
        backend.jobs.rows[job.id] = replace(backend.jobs.rows[job.id], status="succeeded")
        c.job_clock.advance(15)  # type: ignore[attr-defined]
        return await asyncio.wait_for(task, 2)

    assert ids(asyncio.run(go())) == [1]
    assert c.bus._subs[job.id] == []  # noqa: SLF001


def test_sse_waits_for_a_finisher_that_takes_seconds():
    """Between the status and the event lie the session write and the settlement."""
    backend, c, job = world("succeeded")
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        if len(slept) == 4:
            backend.job_events.append(job.id, "done", DONE)

    frames = asyncio.run(asyncio.wait_for(collect(stream(c, job, sleep=sleep)), 2))
    assert ids(frames) == [1] and "event: done" in frames[-1]
    assert slept == [1.0] * 4  # and no longer once it has come


def test_sse_grace_flushes_terminal_event_stored_after_status():
    backend, c, job = world("succeeded")

    async def sleep(_: float) -> None:  # the finisher stores its event during the grace
        await put(c, job, 1, done_last=True)

    frames = asyncio.run(asyncio.wait_for(collect(stream(c, job, sleep=sleep)), 2))
    assert ids(frames) == [1] and "event: done" in frames[0]


def _lossy_bus(c: Container, n: int) -> None:
    @asynccontextmanager
    async def subscribe(job_id: str):
        async def events():
            for i in range(n):
                yield WireEvent(i + 1, "progress", prog(i).model_dump())
            raise BusUnavailable("lost")

        yield events()

    c.bus.subscribe = subscribe  # type: ignore[method-assign]


def test_sse_mid_stream_bus_loss_falls_back_to_poll():
    _, c, job = world()

    async def sleep(_: float) -> None:
        await put(c, job, 1, done_last=True)

    async def go() -> list[str]:
        await put(c, job, 2)
        _lossy_bus(c, 2)
        return await asyncio.wait_for(collect(stream(c, job, sleep=sleep)), 2)

    assert ids(asyncio.run(go())) == [1, 2, 3]


def test_sse_full_buffer_then_bus_failure_never_hangs():
    _, c, job = world()
    c.settings.queue.sse_buffer = 3

    async def sleep(_: float) -> None:
        await put(c, job, 1, done_last=True)

    async def go() -> list[str]:
        await put(c, job, 3)
        _lossy_bus(c, 3)  # fills the buffer exactly, then the bus fails
        return await asyncio.wait_for(collect(stream(c, job, sleep=sleep)), 2)

    assert ids(asyncio.run(go())) == [1, 2, 3, 4]


def test_sse_replays_more_than_one_page():
    _, c, job = world()
    for i in range(1201):
        c.job_events.append(job.id, "progress", prog(i % 100).model_dump())
    c.job_events.append(job.id, "done", DONE.model_dump())
    frames = asyncio.run(asyncio.wait_for(collect(stream(c, job)), 5))
    assert ids(frames) == list(range(1, 1203))
