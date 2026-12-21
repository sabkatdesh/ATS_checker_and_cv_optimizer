"""Server-sent events for a job: replay from the database, then live from the bus.

The bus is subscribed before the replay, so no event falls between the two; a seq at or below
the last one sent is skipped (no duplicates) and a live seq that jumps ahead is back-filled from
the database first (no gaps). A slow client whose buffer fills is closed and resumes with its
last id. With the bus down the stream polls the database. Only event frames and `: ping`
comments are ever written: no exception text.
"""

import asyncio
import json
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import aclosing
from dataclasses import dataclass

import structlog

from app.container import Container
from app.domain.jobs.status import TERMINAL
from app.ports.clock import Clock
from app.ports.progress import BusUnavailable, WireEvent

log = structlog.get_logger("sse")
PAGE = 500
POLL_S = 2.0
TERMINAL_EVENTS = frozenset({"done", "cancelled", "error"})
PING = ": ping\n\n"

Sleep = Callable[[float], Awaitable[None]]


def format_event(e: WireEvent) -> str:
    data = json.dumps(e.data, separators=(",", ":"), ensure_ascii=False)
    return f"id: {e.seq}\nevent: {e.type}\ndata: {data}\n\n"


@dataclass
class _Cursor:
    last: int
    ended: bool = False  # a terminal event was sent


async def _page(c: Container, job_id: str, cur: _Cursor) -> AsyncGenerator[str]:
    """Send every stored event after the cursor, page by page, until none are left."""
    while True:
        rows = await asyncio.to_thread(c.job_events.after, job_id, cur.last, PAGE)
        for r in rows:
            yield _send(WireEvent(r.seq, r.type, r.payload), cur)
        if len(rows) < PAGE:
            return


def _send(e: WireEvent, cur: _Cursor) -> str:
    cur.last = e.seq
    cur.ended = cur.ended or e.type in TERMINAL_EVENTS
    return format_event(e)


async def _is_terminal(c: Container, user_id: str, job_id: str) -> bool:
    job = await asyncio.to_thread(c.jobs.get, user_id, job_id)
    return job is None or job.status in TERMINAL


async def event_stream(
    c: Container,
    user_id: str,
    job_id: str,
    last_id: int,
    clock: Clock,
    *,
    sleep: Sleep = asyncio.sleep,
    tick_s: float = 1.0,
) -> AsyncGenerator[str]:
    q = c.settings.queue
    deadline = clock.now().timestamp() + q.sse_cap_s
    cur = _Cursor(last=max(last_id, 0))
    try:
        async with c.bus.subscribe(job_id) as live:
            inner = _live(c, user_id, job_id, cur, live, clock, deadline, tick_s)
            async with aclosing(inner):  # stop the pump before the subscription is released
                async for frame in inner:
                    yield frame
        return
    except BusUnavailable:
        log.warning("sse_bus_unavailable", job_id=job_id)
    async for frame in _poll(c, user_id, job_id, cur, clock, deadline, sleep):
        yield frame


async def _pump(
    live: AsyncIterator[WireEvent], buf: asyncio.Queue[WireEvent | None], overflow: list[bool]
) -> None:
    """Move bus events into the bounded buffer; None marks the bus lost."""
    try:
        async for e in live:
            try:
                buf.put_nowait(e)
            except asyncio.QueueFull:
                overflow.append(True)
                return
    except BusUnavailable:
        buf.put_nowait(None)


async def _live(
    c: Container,
    user_id: str,
    job_id: str,
    cur: _Cursor,
    live: AsyncIterator[WireEvent],
    clock: Clock,
    deadline: float,
    tick_s: float,
) -> AsyncGenerator[str]:
    q = c.settings.queue
    # One slot beyond the cap so the "bus lost" marker always fits.
    buf: asyncio.Queue[WireEvent | None] = asyncio.Queue(maxsize=q.sse_buffer + 1)
    overflow: list[bool] = []
    pump = asyncio.ensure_future(_pump(live, buf, overflow))
    try:
        terminal = await _is_terminal(c, user_id, job_id)
        async for frame in _page(c, job_id, cur):
            yield frame
        if cur.ended or terminal:
            return
        idle_since = clock.now().timestamp()
        while not cur.ended:
            if overflow:
                log.info("sse_overflow", job_id=job_id)
                return
            now = clock.now().timestamp()
            if now >= deadline:
                return
            try:
                e = await asyncio.wait_for(buf.get(), timeout=tick_s)
            except TimeoutError:
                now = clock.now().timestamp()
                if now - idle_since >= q.sse_ping_s:
                    idle_since = now
                    yield PING
                continue
            if e is None:
                raise BusUnavailable("bus lost mid-stream")
            idle_since = clock.now().timestamp()
            if e.seq <= cur.last:
                continue
            if e.seq > cur.last + 1:  # a hole: fill it from the database first
                async for frame in _page(c, job_id, cur):
                    yield frame
            if e.seq > cur.last:
                yield _send(e, cur)
    finally:
        pump.cancel()
        await asyncio.gather(pump, return_exceptions=True)


async def _poll(
    c: Container,
    user_id: str,
    job_id: str,
    cur: _Cursor,
    clock: Clock,
    deadline: float,
    sleep: Sleep,
) -> AsyncGenerator[str]:
    """No bus: read the database every POLL_S until a terminal event or the cap."""
    ping_s = c.settings.queue.sse_ping_s
    idle_since = clock.now().timestamp()
    while True:
        terminal = await _is_terminal(c, user_id, job_id)
        before = cur.last
        async for frame in _page(c, job_id, cur):
            yield frame
        if cur.ended or terminal:
            return
        now = clock.now().timestamp()
        if cur.last != before:
            idle_since = now
        elif now - idle_since >= ping_s:
            idle_since = now
            yield PING
        if now >= deadline:
            return
        await sleep(POLL_S)
