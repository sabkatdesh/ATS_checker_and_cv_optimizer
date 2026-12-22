"""Racing finishers on one job: exactly one terminal state and exactly one settlement."""

import asyncio

from hypothesis import given, settings
from hypothesis import strategies as st

from app.domain.jobs.events import QuestionItem
from app.domain.jobs.status import TERMINAL
from app.services import job_cancel
from app.services.job_finish import finish_cancelled, finish_failed, finish_succeeded, pause
from tests.fakes.fake_auth import USER_A
from tests.integration.jobs.cancel_world import captured_for, claim, ledger, new_world, start_job

PRICE = 8
OPS = ("succeed", "fail", "cancel_confirm", "enforce_cancel")
# A run the reaper replaced (it claimed an older enqueue_seq) still trying to end the job.
OLD_RUN_OPS = ("old_succeed", "old_fail", "old_cancel", "old_pause")


async def _old_run_op(c, old, name: str) -> None:
    seq = old.enqueue_seq
    if name == "old_succeed":
        won = await finish_succeeded(c, old, if_seq=seq)
    elif name == "old_fail":
        won = await finish_failed(c, old, "INTERNAL", if_seq=seq)
    elif name == "old_cancel":
        won = await finish_cancelled(c, old, if_seq=seq)
    else:
        won = await pause(c, old, "questions", [QuestionItem(id="q1", text="?")], if_seq=seq)
    assert won is False


async def _op(c, job, name: str) -> None:
    current = c.jobs.get_any(job.id)
    if name == "succeed":
        await finish_succeeded(c, current)
    elif name == "fail":
        await finish_failed(c, current, "INTERNAL")
    elif name == "cancel_confirm":  # the user's stop, then the worker confirming it
        try:
            await job_cancel.request_cancel(c, USER_A, job.id)
        except Exception:  # noqa: S110 - a stop of an ended job is refused, which is fine
            pass
        await finish_cancelled(c, c.jobs.get_any(job.id))
    else:
        await job_cancel.enforce_cancel(c, job.id)


@settings(max_examples=60, deadline=None)
@given(st.lists(st.sampled_from(OPS), min_size=1, max_size=5))
def test_finish_race_property(order: list[str]):
    backend, c = new_world()
    job = claim(backend, c, start_job(c, PRICE), "analysed")
    backend.clock.advance(c.settings.queue.stale_after_s + 1)  # enforce_cancel may finalise

    async def main() -> None:
        await asyncio.gather(*(_op(c, job, name) for name in order))

    asyncio.run(main())
    _check_settled_once(backend, job, moved=set(order) != {"enforce_cancel"})


@settings(max_examples=60, deadline=None)
@given(st.lists(st.sampled_from(OPS + OLD_RUN_OPS), min_size=1, max_size=7))
def test_finish_race_with_a_replaced_run_property(order: list[str]):
    """The reaper requeued the job and a new run claimed it: the old run never wins."""
    backend, c = new_world()
    old = claim(backend, c, start_job(c, PRICE), "analysed")
    requeued = backend.jobs.transition(old.id, "requeue", backend.clock.now())
    assert requeued is not None
    assert backend.jobs.claim(old.id, requeued.enqueue_seq, backend.clock.now()) is not None
    backend.clock.advance(c.settings.queue.stale_after_s + 1)

    async def main() -> None:
        ops = (_old_run_op if name in OLD_RUN_OPS else _op for name in order)
        await asyncio.gather(*(op(c, old, name) for op, name in zip(ops, order, strict=True)))

    asyncio.run(main())
    moved = bool(set(order) - {"enforce_cancel", *OLD_RUN_OPS})
    _check_settled_once(backend, old, moved=moved)


@settings(max_examples=60, deadline=None)
@given(st.lists(st.sampled_from(OPS + OLD_RUN_OPS), min_size=1, max_size=7))
def test_finish_race_with_a_requeued_run_property(order: list[str]):
    """The reaper has only just requeued the job (no delivery, no new claim yet). `fail` and
    `cancel` are legal from `queued`, but the old run holds an older seq and never wins."""
    backend, c = new_world()
    old = claim(backend, c, start_job(c, PRICE), "analysed")
    assert backend.jobs.transition(old.id, "requeue", backend.clock.now()) is not None

    async def main() -> None:
        ops = (_old_run_op if name in OLD_RUN_OPS else _op for name in order)
        await asyncio.gather(*(op(c, old, name) for op, name in zip(ops, order, strict=True)))

    asyncio.run(main())
    moved = bool({"fail", "cancel_confirm"} & set(order))  # nothing to succeed or to enforce
    _check_settled_once(backend, old, moved=moved, unmoved="queued")


def _check_settled_once(backend, job, *, moved: bool, unmoved: str = "running") -> None:
    row = backend.jobs.rows[job.id]
    rows = ledger(backend, job)
    settles = [k for k, _, _ in rows if k in ("capture", "release")]
    balance, held = backend.credits.balance(USER_A)
    assert (row.status in TERMINAL) == moved
    if moved:
        assert row.status in ("succeeded", "failed", "cancelled")
        assert held == 0
        assert 1 <= len(settles) <= 2  # one settle: a capture and/or a release of the rest
        assert len([k for k in settles if k == "capture"]) <= 1
        assert len([k for k in settles if k == "release"]) <= 1
        kept = {"succeeded": PRICE, "failed": 0, "cancelled": captured_for(PRICE, "analysed")}
        assert balance == 100 - kept[row.status]
        terminal_events = [
            e.type for e in backend.job_events.after(job.id, 0) if e.type != "cancelling"
        ]
        assert len(terminal_events) == 1
    else:  # only enforce_cancel (nobody asked to stop) or a replaced run: nothing moved
        assert row.status == unmoved
        assert backend.job_events.after(job.id, 0) == []
        assert (balance, held) == (100, PRICE) and settles == []
    # Balance invariant: the ledger rows add up to the balance and the hold.
    assert sum(b for _, b, _ in rows) == balance - 100
    assert sum(h for _, _, h in rows) == held
