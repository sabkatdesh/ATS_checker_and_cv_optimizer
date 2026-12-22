"""Starting a job on real Postgres and Redis, with the app's own routes: a failed enqueue and
its retry, and the times the row carries."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from app.container_jobs import JobPorts
from app.domain.credits.errors import DailyLimitReached
from app.domain.jobs.errors import ConcurrencyLimited, CreationRateLimited
from app.main import create_app
from app.ports.credits import JobLimits, NewJob
from app.ports.queue import QueueUnavailable
from tests.fakes.frozen_clock import FrozenClock
from tests.integration.test_pipeline_offline_fake import JD
from tests.live._inproc import PRICE, claim, current, new_session, run, start
from tests.live._trace import traced

SAME_REQUEST = "m6live-one-request-twice"


class FailsOnce:
    """The real queue, except that the first enqueue does not get through."""

    def __init__(self, queue: Any) -> None:
        self._queue, self.failed = queue, False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._queue, name)

    async def enqueue(self, task: Any, job_id: str, **kw: Any) -> str:
        if not self.failed:
            self.failed = True
            raise QueueUnavailable("ConnectionError")
        return str(await self._queue.enqueue(task, job_id, **kw))


def test_same_key_retry_after_a_503(container, live, db, token: Callable[[str], str]) -> None:
    c = container()
    bearer = {"Authorization": f"Bearer {token(live.user_a)}", "Idempotency-Key": SAME_REQUEST}

    async def story() -> list[httpx.Response]:
        c._queue = FailsOnce(c.queue)  # type: ignore[assignment]  # noqa: SLF001
        transport = httpx.ASGITransport(create_app(c))
        async with httpx.AsyncClient(transport=transport, base_url="http://live") as http:
            body = {"job_description": JD}
            replies = []
            for _ in range(3):
                replies.append(await http.post("/sessions/start", json=body, headers=bearer))
            job_id = replies[1].json()["job_id"]
            assert await c.queue.exists(f"{job_id}:1")
            return replies

    refused, started, replayed = run(c, story())
    assert (refused.status_code, refused.json()["code"]) == (503, "QUEUE_UNAVAILABLE")
    assert started.status_code == replayed.status_code == 202
    assert replayed.json() == started.json()

    jobs = c.pool.connection
    with jobs() as conn:
        rows = conn.execute(
            "select j.id::text as id, j.status, j.error_code, j.idempotency_key, j.input, "
            "s.status as session, r.status as hold from public.jobs j "
            "join public.cv_sessions s on s.id = j.session_id "
            "join public.credit_reservations r on r.id = j.reservation_id "
            "where j.user_id = %s order by j.created_at",
            (live.user_a,),
        ).fetchall()
    assert len(rows) == 2
    first, second = rows
    assert (first["status"], first["error_code"], first["session"], first["hold"]) == (
        "failed",
        "QUEUE_UNAVAILABLE",
        "failed",
        "released",
    )
    assert first["idempotency_key"] is None
    assert second["id"] == started.json()["job_id"]
    assert (second["status"], second["idempotency_key"]) == ("queued", SAME_REQUEST)
    assert (second["session"], second["hold"]) == ("queued", "held")
    assert db.fund(live.user_a, 0)[1] == PRICE  # only the retry holds credits


def test_job_times_come_from_the_apps_clock(container, live, db) -> None:
    at = datetime(2026, 12, 1, 3, 4, 5, 678901, tzinfo=UTC)  # not the database's now()
    clock = FrozenClock(at)
    c = container(job_ports=JobPorts(clock=clock))
    job = run(c, start(c, live.user_a))
    assert (job.created_at, job.enqueued_at) == (at, at)
    clock.advance(1.234567)
    claimed = claim(c, job)
    assert claimed.started_at == claimed.heartbeat_at == clock.now()
    # What the claim's UPDATE returned is what is read back: RunGate.owns compares the two.
    again = c.jobs.transition(job.id, "requeue", clock.now(), if_seq=job.enqueue_seq)
    assert again is not None
    won = c.jobs.claim(job.id, again.enqueue_seq, clock.now())
    assert won is not None and won.started_at == current(c, job.id).started_at == clock.now()


def test_a_real_queue_keeps_one_delivery_per_seq(container, live, db) -> None:
    c = container()

    async def story() -> None:
        job = await start(c, live.user_a)
        delivery = f"{job.id}:{job.enqueue_seq}"
        assert await c.queue.exists(delivery)
        await c.queue.enqueue("generate", job.id, enqueue_seq=job.enqueue_seq)
        await asyncio.sleep(0)
        assert await c.queue.exists(delivery)
        assert not await c.queue.exists(f"{job.id}:{job.enqueue_seq + 1}")

    run(c, story())


def test_a_start_asks_the_database_four_times(container, live, db, token) -> None:
    """The offline budget (tests/integration/jobs/test_start_budget.py), as psycopg sends it."""
    c = container()
    bearer = {"Authorization": f"Bearer {token(live.user_a)}"}

    async def story() -> list[tuple[str, str]]:
        transport = httpx.ASGITransport(create_app(c))
        async with httpx.AsyncClient(transport=transport, base_url="http://live") as http:
            for key in ("m6live-warm-1", "m6live-traced"):  # the first one wakes the connections
                with traced() as trace:
                    headers = bearer | {"Idempotency-Key": key}
                    body = {"job_description": JD}
                    reply = await http.post("/sessions/start", json=body, headers=headers)
                assert reply.status_code == 202, reply.text
        total, held = db.fund(live.user_a, 0)
        assert reply.json()["balance"] == total - held
        return trace.db

    # Not the request's: the pool adding a connection, or checking one that sat idle.
    sent = [
        words for who, words in run(c, story()) if who != "pool" and words != "(connection check)"
    ]
    assert len(sent) == 4, sent


def test_each_limit_refuses_and_writes_nothing(container, live, db) -> None:
    c = container()
    first = run(c, start(c, live.user_a))
    assert first.created_at is not None
    now = first.created_at + timedelta(minutes=10, microseconds=1)
    day = datetime.now(UTC) - timedelta(hours=1)
    tables = ("cv_sessions", "jobs", "credit_reservations")
    before = [db.count(t, live.user_a) for t in tables]
    made, _ = c.jobs.created_since(live.user_a, now - timedelta(hours=1))

    def attempt(cap: int, per_hour: int, daily: int | None) -> None:
        new = new_session(live.user_a)
        job = NewJob(job_id=new.session_id, idempotency_key=f"m6live-{new.session_id}", now=now)
        limits = JobLimits(cap, per_hour)
        idem = f"reserve:{new.session_id}"
        c.generation_start.start(new, PRICE, idem, daily, day, job=job, limits=limits)

    with pytest.raises(ConcurrencyLimited):
        attempt(1, made, 1)  # the first limit in line answers
    with pytest.raises(CreationRateLimited) as rate:
        attempt(100, made, 1)
    assert rate.value.limit == made
    with pytest.raises(DailyLimitReached):
        attempt(100, 1000, 1)
    assert [db.count(t, live.user_a) for t in tables] == before
    if made == 1:  # exact unless this user started something else within the hour
        assert rate.value.retry_after_s == 50 * 60
