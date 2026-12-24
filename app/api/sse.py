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
GRACE_S = 1.0
GRACE_TRIES = 10
# Known limit: concurrent emitters can commit out of order, so a reader may see seq N+1 before
# N is visible and skip N until it reconnects. Accepted: emitters of one job are sequential.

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


async def _seen_the_end(c: Container, job_id: str, last: int) -> bool:
    """True when the event the client already has (Last-Event-ID) was the terminal one."""
    if last <= 0:
        return False
    rows = await asyncio.to_thread(c.job_events.after, job_id, last - 1, 1)
    return bool(rows) and rows[0].seq == last and rows[0].type in TERMINAL_EVENTS


async def _close_flush(
    c: Container, job_id: str, cur: _Cursor, sleep: Sleep
) -> AsyncGenerator[str]:
    """Closing because the job ended. The status flips before its terminal event is stored (the
    session write and the settlement lie between), so read again every GRACE_S until it has
    come. A finisher that died never stores one: give up after GRACE_TRIES."""
    tries = 0
    cur.ended = cur.ended or await _seen_the_end(c, job_id, cur.last)
    while not cur.ended and tries < GRACE_TRIES:
        tries += 1
        await sleep(GRACE_S)
        async for frame in _page(c, job_id, cur):
            yield frame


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
            inner = _live(c, user_id, job_id, cur, live, clock, deadline, tick_s, sleep)
            async with aclosing(inner):  # stop the pump before the subscription is released
                async for frame in inner:
                    yield frame
        return
    except BusUnavailable:
        log.warning("sse_bus_unavailable", job_id=job_id)
    async for frame in _poll(c, user_id, job_id, cur, clock, deadline, sleep):
        yield frame


async def _pump(
    live: AsyncIterator[WireEvent],
    buf: asyncio.Queue[WireEvent | None],
    overflow: list[bool],
    limit: int,
) -> None:
    """Move bus events into the bounded buffer; None marks the bus lost."""
    try:
        async for e in live:
            if buf.qsize() >= limit:  # keep the last slot free for the bus-lost marker
                overflow.append(True)
                return
            buf.put_nowait(e)
    except BusUnavailable:
        buf.put_nowait(None)


def _exc_name(task: "asyncio.Future[None]") -> str | None:
    if task.cancelled():
        return "cancelled"
    exc = task.exception()
    return type(exc).__name__ if exc else None


async def _live(
    c: Container,
    user_id: str,
    job_id: str,
    cur: _Cursor,
    live: AsyncIterator[WireEvent],
    clock: Clock,
    deadline: float,
    tick_s: float,
    sleep: Sleep,
) -> AsyncGenerator[str]:
    q = c.settings.queue
    # The pump stops at sse_buffer events, so the one extra slot is always free for the marker.
    buf: asyncio.Queue[WireEvent | None] = asyncio.Queue(maxsize=q.sse_buffer + 1)
    overflow: list[bool] = []
    pump = asyncio.ensure_future(_pump(live, buf, overflow, q.sse_buffer))
    try:
        terminal = await _is_terminal(c, user_id, job_id)
        async for frame in _page(c, job_id, cur):
            yield frame
        if cur.ended or terminal:
            async for frame in _close_flush(c, job_id, cur, sleep):
                yield frame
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
                if pump.done() and buf.empty() and not overflow:
                    log.warning("sse_pump_ended", job_id=job_id, error=_exc_name(pump))
                    raise BusUnavailable("pump ended") from None
                now = clock.now().timestamp()
                if now - idle_since >= q.sse_ping_s:
                    idle_since = now
                    if await _is_terminal(c, user_id, job_id):  # ended with no terminal event
                        async for frame in _close_flush(c, job_id, cur, sleep):
                            yield frame
                        return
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
            async for frame in _close_flush(c, job_id, cur, sleep):
                yield frame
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
