"""POST /sessions/start as a queued job: one transaction, caps, rate limit, queue health."""

import asyncio
import statistics
import time
import uuid
from datetime import timedelta

import httpx
import pytest

from app.adapters.db.errors import DbUnavailable
from app.config.credit_settings import LimitSettings
from app.config.settings import AppSettings
from app.container import Container
from app.main import create_app
from app.ports.jobs import JobRow
from app.ports.queue import QueueUnavailable
from tests.fakes.backend import FakeBackend, auth_header, fund
from tests.fakes.fake_auth import USER_A
from tests.fakes.frozen_clock import FrozenClock

JD = (
    "About the role: we are hiring a senior Python engineer to join our team. "
    "Responsibilities include building backend services. Requirements: five years of experience, "
    "strong skills, remote friendly. Benefits and salary are competitive. Candidates should apply. "
) * 3
PROFILE = {
    "user_id": USER_A,
    "full_name": "Test Person",
    "email": "test@example.com",
    "education": [{"degree": "BSc", "institution": "Example University"}],
}
PRICE = 8


@pytest.fixture
def backend() -> FakeBackend:
    b = FakeBackend(clock=FrozenClock())
    b.master_profiles.upsert_default(USER_A, dict(PROFILE))
    fund(b, USER_A, 1000)
    return b


def _app(backend: FakeBackend, limits: LimitSettings | None = None):
    settings = AppSettings(_env_file=None, env="test", limits=limits or LimitSettings())
    container = Container(settings, **backend.repos(), pipeline=backend.pipeline, llm=backend.llm)
    return create_app(container)


def _post(client: httpx.AsyncClient, key: str | None = None):
    headers = {**auth_header(), "Idempotency-Key": key or str(uuid.uuid4())}
    return client.post("/sessions/start", json={"job_description": JD}, headers=headers)


def _run(backend: FakeBackend, body, limits: LimitSettings | None = None):
    """Run `body(client)` against the app on one event loop."""

    async def main():
        transport = httpx.ASGITransport(app=_app(backend, limits))
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await body(client)

    return asyncio.run(main())


def _start(backend: FakeBackend, key: str | None = None, limits: LimitSettings | None = None):
    return _run(backend, lambda client: _post(client, key), limits)


def _invariant(backend: FakeBackend, uid: str = USER_A) -> tuple[int, int]:
    rows = [r for r in backend.credits.ledger_rows if r["user_id"] == uid]
    sums = sum(r["delta_balance"] for r in rows), sum(r["delta_held"] for r in rows)
    assert sums == backend.credits.balance(uid)
    return sums


def _seed_job(backend: FakeBackend, status: str, **cols) -> JobRow:
    sid = backend.sessions.seed(USER_A, status="running")
    row = JobRow(
        id=str(uuid.uuid4()),
        session_id=sid,
        user_id=USER_A,
        kind="generate",
        status=status,
        created_at=backend.clock.now() - timedelta(days=1),
        **cols,
    )
    backend.jobs.insert(None, row)
    return row


def test_start_creates_one_job_and_one_reservation(backend):
    r = _start(backend, "start-key-0001")
    assert r.status_code == 202
    body = r.json()
    assert (body["status"], body["price"], body["balance"]) == ("running", PRICE, 1000 - PRICE)
    (job,) = backend.jobs.rows.values()
    (res_id,) = backend.credit_ops.reservations
    assert body["job_id"] == job.id
    assert (job.kind, job.status, job.session_id) == ("generate", "queued", body["thread_id"])
    assert (job.reservation_id, job.idempotency_key) == (res_id, "start-key-0001")
    assert job.enqueue_seq == 1 and job.created_at == backend.clock.now()
    assert backend.sessions.raw(body["thread_id"])["status"] == "queued"
    assert asyncio.run(backend.queue.exists(f"{job.id}:1"))
    assert backend.pipeline.calls == []  # the request never runs the pipeline
    assert _invariant(backend) == (1000, PRICE)


def test_start_same_key_one_job(backend):
    first = _start(backend, "same-key-0001")
    ledger = list(backend.credits.ledger_rows)
    second = _start(backend, "same-key-0001")
    assert (second.status_code, second.json()) == (202, first.json())
    assert len(backend.jobs.rows) == 1
    assert len(backend.credit_ops.reservations) == 1
    assert backend.credits.ledger_rows == ledger


def test_start_parallel_same_key(backend):
    async def both(client):
        return await asyncio.gather(_post(client, "race-key-0001"), _post(client, "race-key-0001"))

    replies = _run(backend, both)
    codes = sorted(r.status_code for r in replies)
    assert codes in ([202, 202], [202, 409])
    if codes == [202, 409]:
        conflict = next(r for r in replies if r.status_code == 409)
        assert conflict.json()["code"] == "IDEMPOTENCY_IN_PROGRESS"
    else:
        assert replies[0].json() == replies[1].json()
    assert len(backend.jobs.rows) == 1
    assert len(backend.credit_ops.reservations) == 1


def test_start_at_cap_429(backend):
    _seed_job(backend, "running")  # a never-paid user may run one at a time
    before = backend.credits.balance(USER_A)
    r = _start(backend)
    assert r.status_code == 429
    body = r.json()
    assert body["code"] == "CONCURRENCY_LIMIT"
    assert body["retry_after"] == LimitSettings().concurrency_retry_after_s
    assert r.headers["Retry-After"] == str(body["retry_after"])
    assert r.headers["content-type"] == "application/problem+json"
    assert backend.credits.balance(USER_A) == before
    assert len(backend.jobs.rows) == 1 and backend.credit_ops.reservations == {}


def test_paid_user_cap_is_two(backend):
    backend.profiles.paid.add(USER_A)
    _seed_job(backend, "queued")
    assert _start(backend).status_code == 202
    assert _start(backend).json()["code"] == "CONCURRENCY_LIMIT"


def test_awaiting_job_does_not_count_toward_cap(backend):
    _seed_job(backend, "awaiting_input")
    _seed_job(backend, "succeeded")
    assert _start(backend).status_code == 202


def test_start_rate_limited_429(backend):
    backend.profiles.paid.add(USER_A)
    clock = backend.clock
    limits = LimitSettings(concurrency_paid=100)
    first_at = clock.now()
    for _ in range(10):
        assert _start(backend, limits=limits).status_code == 202
        clock.advance(60)  # the 10th lands at first_at + 9 min
    ledger = list(backend.credits.ledger_rows)
    r = _start(backend, limits=limits)  # now = first_at + 10 min
    assert r.status_code == 429
    assert r.json()["code"] == "RATE_LIMITED"
    expected = int((first_at + timedelta(hours=1) - clock.now()).total_seconds())
    assert r.json()["retry_after"] == expected == 50 * 60
    assert r.headers["Retry-After"] == str(expected)
    assert len(backend.jobs.rows) == 10
    assert backend.credits.ledger_rows == ledger
    clock.advance(expected)
    assert _start(backend, limits=limits).status_code == 202


def test_redis_down_before_reserve_503_no_rows(backend):
    backend.queue.down = True
    r = _start(backend)
    assert (r.status_code, r.json()["code"]) == (503, "QUEUE_UNAVAILABLE")
    assert r.headers["content-type"] == "application/problem+json"
    assert backend.sessions.rows == {}
    assert backend.jobs.rows == {}
    assert backend.credit_ops.reservations == {}
    assert backend.idempotency.rows == {}  # a retry with the same key runs again


def test_enqueue_fails_after_commit_compensates(backend):
    async def down(*args, **kwargs):
        raise QueueUnavailable("down")

    backend.queue.enqueue = down
    r = _start(backend, "lost-key-0001")
    assert (r.status_code, r.json()["code"]) == (503, "QUEUE_UNAVAILABLE")
    (job,) = backend.jobs.rows.values()
    assert (job.status, job.error_code, job.idempotency_key) == (
        "failed",
        "QUEUE_UNAVAILABLE",
        None,
    )
    (session,) = backend.sessions.rows.values()
    assert session["status"] == "failed"
    (reservation,) = backend.credit_ops.reservations.values()
    assert (reservation.row.status, reservation.row.captured) == ("released", 0)
    assert _invariant(backend) == (1000, 0)
    assert backend.idempotency.rows == {}


def test_retry_with_the_same_key_after_compensation_starts(backend):
    real_enqueue = backend.queue.enqueue

    async def down(*args, **kwargs):
        raise QueueUnavailable("down")

    backend.queue.enqueue = down
    assert _start(backend, "lost-key-0002").status_code == 503
    backend.queue.enqueue = real_enqueue
    r = _start(backend, "lost-key-0002")
    assert r.status_code == 202
    live = [j for j in backend.jobs.rows.values() if j.status == "queued"]
    assert [j.idempotency_key for j in live] == ["lost-key-0002"]
    assert _invariant(backend) == (1000, PRICE)


def test_enqueue_fails_after_a_worker_claimed_the_job_keeps_the_start(backend):
    """The enqueue timed out after Redis took the job, and a worker already claimed it."""

    async def taken_then_timeout(task, job_id, *, enqueue_seq, defer_s=0):
        backend.jobs.claim(job_id, enqueue_seq, backend.clock.now())
        raise QueueUnavailable("timeout")

    backend.queue.enqueue = taken_then_timeout
    r = _start(backend, "claimed-key-01")
    assert r.status_code == 202
    (job,) = backend.jobs.rows.values()
    assert (job.status, job.idempotency_key) == ("running", "claimed-key-01")
    assert r.json()["job_id"] == job.id
    (reservation,) = backend.credit_ops.reservations.values()
    assert reservation.row.status == "held"
    assert _invariant(backend) == (1000, PRICE)
    assert backend.idempotency.rows  # the key is kept: a retry replays, it does not restart


def test_enqueue_fails_and_the_db_is_unreachable_keeps_the_start(backend):
    """The job's state is unknown: it stays queued for the reaper and the hold stays."""

    async def down(*args, **kwargs):
        raise QueueUnavailable("down")

    def db_down(*args, **kwargs):
        raise DbUnavailable

    backend.queue.enqueue = down
    backend.jobs.transition = db_down
    r = _start(backend)
    assert r.status_code == 202
    (job,) = backend.jobs.rows.values()
    assert job.status == "queued"
    assert backend.sessions.raw(r.json()["thread_id"])["status"] == "queued"
    assert _invariant(backend) == (1000, PRICE)


def test_start_202_fast_with_slow_llm(backend):
    def slow_run(**kwargs):
        time.sleep(20)  # a request that ran the pipeline would take this long
        return {}

    backend.pipeline.run = slow_run
    backend.profiles.paid.add(USER_A)
    limits = LimitSettings(concurrency_paid=100, job_creations_per_hour=100)

    async def fifty(client):
        took = []
        for _ in range(50):
            t0 = time.perf_counter()
            r = await _post(client)
            took.append(time.perf_counter() - t0)
            assert r.status_code == 202
        return took

    took = _run(backend, fifty, limits)
    p95 = statistics.quantiles(took, n=20)[-1]
    assert p95 < 0.3, f"p95 {p95:.3f}s"
    assert len(backend.jobs.rows) == 50
