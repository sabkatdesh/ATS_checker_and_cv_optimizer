"""Races on real Postgres: whoever ends, claims or starts a job first, exactly one wins and the
credits move once."""

import asyncio
import threading
import uuid
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest

from app.container import Container
from app.domain.jobs.errors import JobNotCancellable
from app.domain.jobs.status import TERMINAL
from app.ports.jobs import JobRow
from app.ports.queue import QueueUnavailable
from app.services import job_cancel
from app.services.job_finish import finish_cancelled, finish_failed, finish_succeeded
from scripts.check_ledger import check
from tests.live._inproc import PRICE, claim, current, new_session, run, start

FINISHERS = 20
KEPT = {"succeeded": PRICE, "failed": 0, "cancelled": 2}  # analysed: the fee stays


def together[T](calls: list[Callable[[], T]]) -> list[T]:
    """Every call on its own thread, released at once."""
    gate = threading.Barrier(len(calls), timeout=30)

    def go(call: Callable[[], T]) -> T:
        gate.wait()
        return call()

    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        return list(pool.map(go, calls))


async def _finisher(c: Container, job: JobRow, kind: int) -> bool:
    """One of the ways a job ends; True when this one ended it."""
    if kind == 0:
        return await finish_succeeded(c, job, if_seq=job.enqueue_seq)
    if kind == 1:
        return await finish_failed(c, job, "INTERNAL")
    if kind == 2:
        return await finish_cancelled(c, job)
    try:
        await job_cancel.request_cancel(c, job.user_id, job.id)
    except JobNotCancellable:
        return False
    return await finish_cancelled(c, job, if_seq=job.enqueue_seq)


@pytest.mark.parametrize("round_", range(4))
def test_parallel_finishers_pg(container, live, db, round_: int) -> None:
    c = container()

    async def race() -> tuple[JobRow, list[bool]]:
        job = claim(c, await start(c, live.user_a))
        # Another order each round, so another kind has the head start.
        kinds = [(i + round_) % 4 for i in range(FINISHERS)]
        return job, await asyncio.gather(*(_finisher(c, job, kind) for kind in kinds))

    job, won = run(c, race())
    assert won.count(True) == 1, Counter(won)
    row = current(c, job.id)
    assert row.status in TERMINAL
    kept = KEPT[row.status]
    moved = {"capture": kept, "release": PRICE - kept}
    settled = db.settlement(live.user_a, str(job.session_id))
    assert settled == {k: v for k, v in moved.items() if v}
    ends = [e["type"] for e in db.events(job.id) if e["type"] in ("done", "error", "cancelled")]
    assert len(ends) == 1
    assert db.session(str(job.session_id))["status"] == row.status
    assert check(c.ledger_audit) == 0


def test_claim_or_abandon_one_winner(container, live, db) -> None:
    c = container()
    outcomes: Counter[str] = Counter()

    async def rounds() -> None:
        for i in range(15):
            job = await start(c, live.user_a)
            now = c.job_clock.now()
            fields: dict[str, Any] = {"error_code": "QUEUE_UNAVAILABLE", "idempotency_key": None}
            calls = [
                lambda j=job, n=now: c.jobs.claim(j.id, j.enqueue_seq, n),
                lambda j=job, n=now, f=fields: c.jobs.transition(j.id, "abandon", n, **f),
            ]
            step = 1 if i % 2 else -1  # each of them is the first to be sent half the time
            claimed, abandoned = (await asyncio.to_thread(together, calls[::step]))[::step]
            assert (claimed is None) != (abandoned is None)
            winner = "claimed" if claimed else "abandoned"
            assert current(c, job.id).status == {"claimed": "running"}.get(winner, "failed")
            outcomes[winner] += 1
            if claimed:
                assert await finish_failed(c, claimed, "INTERNAL")
            else:
                c.credits_service.release(str(job.reservation_id))

    run(c, rounds())
    print(f"claim against abandon: {dict(outcomes)}")  # noqa: T201


def test_a_start_stands_when_its_worker_was_faster_than_the_error(container, live, db) -> None:
    """The enqueue reached Redis but its reply was lost, and a worker has claimed the job."""
    c = container()

    class ClaimedThenLost:
        async def ping(self) -> None: ...

        async def enqueue(self, task: str, job_id: str, *, enqueue_seq: int, defer_s: float = 0):
            now = c.job_clock.now()
            assert await asyncio.to_thread(c.jobs.claim, job_id, enqueue_seq, now)
            raise QueueUnavailable("TimeoutError")

    c._queue = ClaimedThenLost()  # type: ignore[assignment]  # noqa: SLF001
    job = run(c, start(c, live.user_a))
    assert (job.status, job.error_code) == ("running", None)
    held = db.admin.execute(
        "select status from public.credit_reservations where id = %s", (job.reservation_id,)
    )
    assert held.fetchone()["status"] == "held"


def test_concurrent_starts_cap_pg(stack, user_a, db) -> None:
    stack.api()
    replies = together([user_a.try_start for _ in range(20)])
    codes = Counter((r.status_code, r.json().get("code")) for r in replies)
    assert codes == {(202, None): 1, (429, "CONCURRENCY_LIMIT"): 19}
    for r in replies:
        if r.status_code == 429:
            assert int(r.headers["Retry-After"]) >= 1
    tables = ("cv_sessions", "jobs", "credit_reservations")
    assert [db.count(table, user_a.id) for table in tables] == [1, 1, 1]
    assert db.fund(user_a.id, 0)[1] == PRICE  # one hold


def test_parallel_starts_with_one_key_make_one_job(stack, user_a, db) -> None:
    stack.api()
    key = str(uuid.uuid4())
    replies = together([lambda: user_a.try_start(key=key) for _ in range(10)])
    codes = Counter((r.status_code, r.json().get("code")) for r in replies)
    assert set(codes) <= {(202, None), (409, "IDEMPOTENCY_IN_PROGRESS")}
    started = {r.json()["job_id"] for r in replies if r.status_code == 202}
    assert len(started) == 1 and db.count("jobs", user_a.id) == 1
    late = user_a.try_start(key=key)
    assert late.status_code == 202 and {late.json()["job_id"]} == started


def test_the_hourly_limit_holds_for_parallel_imports(container, live, db) -> None:
    c = container()

    def create() -> bool:
        row = JobRow(
            id=str(uuid.uuid4()),
            session_id=None,
            user_id=live.user_a,
            kind="import_profile",
            status="queued",
            input={"cv_text": "x"},
            created_at=c.job_clock.now(),
        )
        try:
            c.jobs.create_limited(row, 3)
        except Exception as exc:  # noqa: BLE001 - checked by name
            assert type(exc).__name__ == "CreationRateLimited"
            assert 1 <= exc.retry_after_s <= 3600  # type: ignore[attr-defined]
            return False
        return True

    assert together([create] * 8).count(True) == 3


def test_a_result_is_taken_once_by_parallel_reads(container, live, db) -> None:
    c = container()
    job_id, now = str(uuid.uuid4()), c.job_clock.now()
    row = JobRow(
        id=job_id,
        session_id=None,
        user_id=live.user_a,
        kind="import_profile",
        status="succeeded",
        result={"meta": {}},
        created_at=now,
        finished_at=now,
    )
    c.jobs.create_limited(row, 1000)
    taken = together([lambda: c.jobs.take_result(live.user_a, job_id, now)] * 8)
    assert [r for r in taken if r is not None] == [{"meta": {}}]


def test_a_refused_start_writes_nothing(container, live, db) -> None:
    """Too few credits for the price: the session and the job roll back with the hold."""
    from app.domain.credits.errors import InsufficientCredits
    from app.ports.credits import NewJob

    c = container()
    before = [db.count(t, live.user_a) for t in ("cv_sessions", "jobs", "credit_reservations")]
    job = NewJob(job_id=str(uuid.uuid4()), idempotency_key="m6live-poor", now=c.job_clock.now())
    with pytest.raises(InsufficientCredits):
        c.credits_service.start(new_session(live.user_a, 1_000_000), job)
    after = [db.count(t, live.user_a) for t in ("cv_sessions", "jobs", "credit_reservations")]
    assert after == before
