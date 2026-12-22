"""The reaper's repairs on real Postgres (every rule's SQL runs in each pass), and its cron."""

import time
from datetime import timedelta
from typing import Any

from app.adapters.db import jobs_sql
from app.container import Container
from app.ports.jobs import JobRow
from app.services.generation import COVER_LETTER_OPTIONS
from app.services.job_resume import resume_job
from app.workers.reaper import ReapReport, reap
from app.workers.run_gate import RunGate
from app.workers.tasks.generate import generate
from app.workers.tasks.resume import resume, resume_cover_letter
from tests.live._client import ANSWER
from tests.live._inproc import PRICE, claim, current, run, start
from tests.live._procs import FAST, latency
from tests.remote._credit_helpers import insert_session_row
from tests.remote._helpers import insert_checkpoint_rows, lg_counts, reserve

LONG_AGO = timedelta(seconds=400)  # past the reaper's grace for a finisher still at work


def _ctx(c: Container) -> dict[str, Any]:
    return {"c": c, "gate": RunGate(2), "reaper_seen": set()}


async def _paused(c: Container, ctx: dict[str, Any], user_id: str, **kw: Any) -> JobRow:
    job = await start(c, user_id, **kw)
    await generate(ctx, job.id, job.enqueue_seq)
    job = current(c, job.id)
    assert job.status == "awaiting_input"
    return job


def test_unanswered_questions_expire_and_keep_the_fee(container, live, db) -> None:
    c = container()

    async def story() -> tuple[JobRow, ReapReport]:
        ctx = _ctx(c)
        job = await _paused(c, ctx, live.user_a)
        quiet = await reap(ctx)
        assert (quiet.counts, quiet.errors) == ({}, 0)
        db.set_job(job.id, expires_at=c.job_clock.now() - timedelta(seconds=1))
        return job, await reap(ctx)

    job, report = run(c, story())
    assert (report.counts, report.errors) == ({"expired": 1}, 0)
    assert current(c, job.id).status == "expired"
    assert db.session(str(job.session_id))["status"] == "expired"
    settled = db.settlement(live.user_a, str(job.session_id))
    assert settled == {"capture": 2, "release": PRICE - 2}


def test_unchosen_letter_options_finish_the_cv_without_the_letter(container, live, db) -> None:
    c = container()

    async def story() -> JobRow:
        ctx = _ctx(c)
        job = await _paused(c, ctx, live.user_a, price=PRICE + 5, cover_letter=True)
        session = c.sessions.get(live.user_a, str(job.session_id))
        assert session is not None
        await resume_job(c, live.user_a, session, "resume", {"reply": ANSWER})
        await resume(ctx, job.id, current(c, job.id).enqueue_seq)
        session = c.sessions.get(live.user_a, str(job.session_id))
        assert session is not None and session.awaiting_kind == COVER_LETTER_OPTIONS
        db.set_job(job.id, expires_at=c.job_clock.now() - timedelta(seconds=1))
        report = await reap(ctx)
        assert (report.counts, report.errors) == ({"letter_declined": 1}, 0)
        await resume_cover_letter(ctx, job.id, current(c, job.id).enqueue_seq)
        return current(c, job.id)

    job = run(c, story())
    assert (job.status, job.error_code) == ("succeeded", None)
    row = db.session(str(job.session_id))
    assert (
        row["status"] == "succeeded" and row["current_render_id"] and not row["cover_letter_text"]
    )
    settled = db.settlement(live.user_a, str(job.session_id))
    assert settled == {"capture": PRICE, "release": 5}


def test_what_a_crash_split_apart_is_repaired(container, live, db) -> None:
    """A finisher died right after its job CAS: the session is open, the hold is held and the
    checkpoints are still there."""
    c = container()

    async def story() -> tuple[JobRow, list[ReapReport]]:
        ctx = _ctx(c)
        job = claim(c, await start(c, live.user_a), "rewrite_started")
        ended = c.job_clock.now() - LONG_AGO
        assert c.jobs.transition(job.id, "fail", ended, error_code="INTERNAL") is not None
        insert_checkpoint_rows(db.admin, str(job.session_id))
        return job, [await reap(ctx), await reap(ctx)]

    job, (first, second) = run(c, story())
    assert first.errors == second.errors == 0
    assert first.counts["sessions_closed"] == first.counts["settled"] == 1
    assert second.counts == {}
    assert db.session(str(job.session_id))["status"] == "failed"
    assert db.settlement(live.user_a, str(job.session_id)) == {"release": PRICE}
    assert set(lg_counts(db.admin, str(job.session_id)).values()) == {0}


def test_a_hold_that_no_job_owns_is_given_back(container, live, db) -> None:
    c = container()
    old = c.job_clock.now() - LONG_AGO
    sid = insert_session_row(db.admin, live.user_a, "failed", created_at=old, updated_at=old)
    reserve(db.admin, live.user_a, sid, PRICE, f"reserve:{sid}")

    async def story() -> ReapReport:
        return await reap(_ctx(c))

    report = run(c, story())
    assert (report.counts, report.errors) == ({"released": 1}, 0)
    assert db.settlement(live.user_a, sid) == {"release": PRICE}


def test_a_lost_delivery_is_made_again(container, live, db) -> None:
    c = container()

    async def story() -> None:
        job = await start(c, live.user_a)
        await c.queue.abort(f"{job.id}:{job.enqueue_seq}", timeout_s=0.1)
        await c.queue._redis.flushdb()  # noqa: SLF001 - the test's own db 15
        assert (await reap(_ctx(c))).counts == {}  # within the first minute it may be in flight
        lost = c.job_clock.now() - timedelta(seconds=61)
        db.set_job(job.id, enqueued_at=lost, created_at=lost)
        assert (await reap(_ctx(c))).counts == {"reenqueued": 1}
        assert await c.queue.exists(f"{job.id}:{job.enqueue_seq + 1}")

    run(c, story())


def test_the_cron_runs_once_a_minute_for_both_workers(stack, db) -> None:
    workers = [stack.worker(**FAST, **latency(every=1)) for _ in range(2)]
    time.sleep(125)
    minutes = [
        e["timestamp"][:16]
        for w in workers
        for e in w.events()
        if e["event"].endswith("→ cron:reap()")
    ]
    print(f"{len(minutes)} reaper ticks in 125 s on two workers")  # noqa: T201
    assert len(minutes) == len(set(minutes)) and 2 <= len(minutes) <= 3


def test_the_reapers_queries_have_their_indexes(db) -> None:
    """Small tables are scanned whatever the index, so the plans are asked for without that."""
    sql = "select indexname from pg_indexes where schemaname = 'public'"
    names = {r["indexname"] for r in db.admin.execute(sql).fetchall()}
    wanted = {
        "jobs_awaiting_expiry_idx": (
            jobs_sql.AWAITING_EXPIRED.replace("%s", "now()"),
            "jobs_awaiting_expiry_idx",
        ),
        "jobs_finished_idx": (
            "select id from public.jobs where result is not null and finished_at < now()",
            "jobs_finished_idx",
        ),
        "job_events_created_idx": (
            "select 1 from public.job_events where created_at < now()",
            "job_events_created_idx",
        ),
        "credit_reservations_held_idx": (
            "select id from public.credit_reservations where status = 'held' order by created_at",
            "credit_reservations_held_idx",
        ),
    }
    assert set(wanted) <= names
    with db.admin.transaction():
        db.admin.execute("set local enable_seqscan = off")
        for query, index in wanted.values():
            rows = db.admin.execute("explain " + query).fetchall()
            assert index in str(rows), index
