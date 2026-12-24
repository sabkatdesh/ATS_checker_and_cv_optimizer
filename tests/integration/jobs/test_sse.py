"""SSE: auth and scoping before streaming, replay, live, no dupes, no gaps, ping, cap, overflow,
the bus-down poll. Streams driven through ASGI end on a terminal event (httpx buffers a body)."""

import asyncio
import uuid
from collections.abc import AsyncGenerator, AsyncIterator

import httpx

from app.api.sse import event_stream
from app.config.settings import AppSettings
from app.container import Container
from app.domain.jobs.events import DoneData, ProgressData
from app.main import create_app
from app.ports.jobs import JobRow
from app.ports.progress import WireEvent
from app.services.job_events import emit
from tests.fakes.backend import FakeBackend, auth_header
from tests.fakes.fake_auth import TOKEN_B, USER_A
from tests.fakes.frozen_clock import FrozenClock
from tests.fakes.job_worker import seed_job

DONE = DoneData(job_id="j")


def world(status: str = "running") -> tuple[FakeBackend, Container, JobRow]:
    backend = FakeBackend(clock=FrozenClock())
    c = Container(
        AppSettings(_env_file=None, env="test"), **backend.repos(), pipeline=backend.pipeline
    )
    return backend, c, seed_job(backend, USER_A, str(uuid.uuid4()), status)


def prog(n: int) -> ProgressData:
    return ProgressData(stage="rewrite", pct=n, message_key="k")


async def put(c: Container, job: JobRow, n: int, *, done_last: bool = False) -> None:
    for i in range(n):
        last = done_last and i == n - 1
        await emit(c, job.id, "done" if last else "progress", DONE if last else prog(i))


def ids(frames: list[str]) -> list[int]:
    return [int(f.split("\n")[0][4:]) for f in frames if f.startswith("id: ")]


def stream(c: Container, job: JobRow, last: int = 0, **kw) -> AsyncGenerator[str]:
    return event_stream(c, USER_A, job.id, last, c.job_clock, tick_s=0.005, **kw)


async def collect(agen: AsyncIterator[str]) -> list[str]:
    return [f async for f in agen]


async def settle() -> None:
    for _ in range(5):
        await asyncio.sleep(0.01)


async def _nosleep(_: float) -> None:
    return None


def get(c: Container, path: str, headers: dict[str, str] | None = None) -> httpx.Response:
    async def go() -> httpx.Response:
        transport = httpx.ASGITransport(app=create_app(c))
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            return await client.get(path, headers=headers)

    return asyncio.run(go())


def test_sse_requires_token_401():
    _, c, job = world()
    assert get(c, f"/jobs/{job.id}/events").status_code == 401


def test_sse_expired_token_401():
    _, c, job = world()
    r = get(c, f"/jobs/{job.id}/events", {"Authorization": "Bearer expired-token"})
    assert r.status_code == 401
    assert "event:" not in r.text


def test_sse_other_user_404():
    _, c, job = world()
    asyncio.run(put(c, job, 2))
    for jid in (job.id, str(uuid.uuid4())):
        r = get(c, f"/jobs/{jid}/events", auth_header(TOKEN_B))
        assert r.status_code == 404 and "event:" not in r.text


def test_sse_headers_and_frame_via_asgi():
    _, c, job = world()
    asyncio.run(put(c, job, 2, done_last=True))
    r = get(c, f"/jobs/{job.id}/events", auth_header())
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["cache-control"] == "no-store" and r.headers["x-accel-buffering"] == "no"
    assert r.text == (
        'id: 1\nevent: progress\ndata: {"stage":"rewrite","pct":0,"message_key":"k"}\n\n'
        'id: 2\nevent: done\ndata: {"session_id":null,"job_id":"j"}\n\n'
    )


def test_sse_replays_then_streams_live():
    _, c, job = world()

    async def go() -> list[str]:
        await put(c, job, 2)
        task = asyncio.ensure_future(collect(stream(c, job)))
        await settle()
        await put(c, job, 2, done_last=True)
        return await asyncio.wait_for(task, 2)

    assert ids(asyncio.run(go())) == [1, 2, 3, 4]


def test_sse_replay_after_drop():
    _, c, job = world()

    async def first() -> None:
        await put(c, job, 3)
        agen = stream(c, job)
        assert ids([await anext(agen) for _ in range(3)]) == [1, 2, 3]
        await agen.aclose()  # the client drops
        assert c.bus._subs[job.id] == []  # noqa: SLF001 - the subscription is released
        await put(c, job, 4, done_last=True)

    asyncio.run(first())
    r = get(c, f"/jobs/{job.id}/events", {**auth_header(), "Last-Event-ID": "3"})
    assert ids(r.text.split("\n\n")) == [4, 5, 6, 7]
    q = get(c, f"/jobs/{job.id}/events?last_event_id=5", auth_header())
    assert ids(q.text.split("\n\n")) == [6, 7]
    bad = get(c, f"/jobs/{job.id}/events", {**auth_header(), "Last-Event-ID": "junk"})
    assert ids(bad.text.split("\n\n")) == [1, 2, 3, 4, 5, 6, 7]


def test_sse_no_duplicate_when_event_in_replay_and_live():
    _, c, job = world()
    real_after = c.job_events.after
    loop_holder: list[asyncio.AbstractEventLoop] = []

    def after(job_id, after_seq, limit=500):
        if after_seq == 0 and not hasattr(after, "done"):
            after.done = True  # type: ignore[attr-defined]
            seq = c.job_events.append(job_id, "progress", prog(9).model_dump())
            ev = WireEvent(seq, "progress", prog(9).model_dump())
            asyncio.run_coroutine_threadsafe(c.bus.publish(job_id, ev), loop_holder[0]).result()
        return real_after(job_id, after_seq, limit)

    c.job_events.after = after  # type: ignore[method-assign]

    async def go() -> list[str]:
        loop_holder.append(asyncio.get_running_loop())
        await put(c, job, 1)
        task = asyncio.ensure_future(collect(stream(c, job)))
        await settle()
        await put(c, job, 1, done_last=True)
        return await asyncio.wait_for(task, 2)

    assert ids(asyncio.run(go())) == [1, 2, 3]


def test_sse_backfills_a_hole_from_the_db():
    _, c, job = world()

    async def go() -> list[str]:
        await put(c, job, 1)
        task = asyncio.ensure_future(collect(stream(c, job)))
        await settle()
        for _ in range(2):  # seq 2 and 3 reach the DB only; the bus never carried them
            c.job_events.append(job.id, "progress", prog(5).model_dump())
        await emit(c, job.id, "done", DONE)  # seq 4 arrives live, ahead of last_sent + 1
        return await asyncio.wait_for(task, 2)

    assert ids(asyncio.run(go())) == [1, 2, 3, 4]


def test_sse_ping_every_15s():
    _, c, job = world()

    async def go() -> None:
        agen = stream(c, job)
        nxt = asyncio.ensure_future(anext(agen))
        await settle()
        c.job_clock.advance(14)  # type: ignore[attr-defined]
        await settle()
        assert not nxt.done()
        c.job_clock.advance(1)  # type: ignore[attr-defined]
        assert await asyncio.wait_for(nxt, 1) == ": ping\n\n"
        nxt = asyncio.ensure_future(anext(agen))
        c.job_clock.advance(15)  # type: ignore[attr-defined]
        assert await asyncio.wait_for(nxt, 1) == ": ping\n\n"
        await agen.aclose()

    asyncio.run(go())


def test_sse_closes_at_30_min():
    _, c, job = world()

    async def go() -> list[str]:
        await put(c, job, 1)
        task = asyncio.ensure_future(collect(stream(c, job)))
        await settle()
        assert not task.done()
        c.job_clock.advance(1800)  # type: ignore[attr-defined]
        return await asyncio.wait_for(task, 2)

    frames = asyncio.run(go())
    assert ids(frames) == [1]
    assert c.bus._subs[job.id] == []  # noqa: SLF001


def test_sse_closes_after_terminal():
    _, c, job = world()

    async def live() -> list[str]:
        task = asyncio.ensure_future(collect(stream(c, job)))
        await settle()
        await put(c, job, 2, done_last=True)
        return await asyncio.wait_for(task, 2)

    assert ids(asyncio.run(live())) == [1, 2]
    # A job already terminal with every event replayed closes at once, even without a done event.
    _, c2, finished = world("succeeded")
    asyncio.run(put(c2, finished, 2))
    frames = asyncio.run(asyncio.wait_for(collect(stream(c2, finished, sleep=_nosleep)), 2))
    assert ids(frames) == [1, 2]


def test_sse_slow_client_closes_and_replays():
    _, c, job = world()
    c.settings.queue.sse_buffer = 3

    async def go() -> tuple[list[str], list[str]]:
        await put(c, job, 1)
        agen = stream(c, job)
        got = [await anext(agen)]
        await put(c, job, 9)  # the client reads nothing while 9 events arrive
        await settle()
        got += [f async for f in agen]  # the stream closes instead of buffering without bound
        await put(c, job, 1, done_last=True)
        resumed = await asyncio.wait_for(collect(stream(c, job, ids(got)[-1])), 2)
        return got, resumed

    got, resumed = asyncio.run(go())
    assert len(got) < 10
    assert ids(got + resumed) == list(range(1, 12))
    assert c.bus._subs[job.id] == []  # noqa: SLF001


def test_sse_bus_down_falls_back_to_db_poll():
    _, c, job = world()
    c.bus.down = True  # type: ignore[attr-defined]
    calls: list[float] = []

    async def sleep(s: float) -> None:
        calls.append(s)
        c.job_clock.advance(s)  # type: ignore[attr-defined]
        await put(c, job, 1, done_last=len(calls) == 2)

    async def go() -> list[str]:
        await put(c, job, 2)
        return await asyncio.wait_for(collect(stream(c, job, sleep=sleep)), 2)

    frames = asyncio.run(go())
    assert ids(frames) == [1, 2, 3, 4]
    assert calls == [2.0, 2.0]


def test_sse_poll_mode_pings_and_caps():
    _, c, job = world()
    c.bus.down = True  # type: ignore[attr-defined]

    async def sleep(s: float) -> None:
        c.job_clock.advance(s * 5)  # type: ignore[attr-defined]

    frames = asyncio.run(asyncio.wait_for(collect(stream(c, job, sleep=sleep)), 2))
    assert frames and set(frames) == {": ping\n\n"}


def test_sse_stream_carries_no_exception_text():
    _, c, job = world()
    c.bus.down = True  # type: ignore[attr-defined]

    async def sleep(_: float) -> None:
        await put(c, job, 1, done_last=True)

    frames = asyncio.run(collect(stream(c, job, sleep=sleep)))
    assert all(f.startswith(("id: ", ": ping")) for f in frames)


def test_reconnect_after_terminal_closes_without_waiting():
    _, c, job = world("succeeded")
    asyncio.run(put(c, job, 3, done_last=True))
    waited: list[float] = []

    async def sleep(seconds: float) -> None:
        waited.append(seconds)

    frames = asyncio.run(collect(stream(c, job, last=3, sleep=sleep)))
    assert frames == [] and waited == []


def test_retry_after_is_readable_by_the_browser():
    _, c, _ = world()
    origin = c.settings.api.cors_origins[0]
    r = get(c, "/health", headers={"Origin": origin})
    assert "Retry-After" in r.headers["access-control-expose-headers"]
