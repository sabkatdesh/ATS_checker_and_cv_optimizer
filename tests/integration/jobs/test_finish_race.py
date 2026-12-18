"""Racing finishers on one job: exactly one terminal state and exactly one settlement."""

import asyncio

from hypothesis import given, settings
from hypothesis import strategies as st

from app.domain.jobs.status import TERMINAL
from app.services import job_cancel
from app.services.job_finish import finish_cancelled, finish_failed, finish_succeeded
from tests.fakes.fake_auth import USER_A
from tests.integration.jobs.cancel_world import captured_for, claim, ledger, new_world, start_job

PRICE = 8
OPS = ("succeed", "fail", "cancel_confirm", "enforce_cancel")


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
    row = backend.jobs.rows[job.id]
    rows = ledger(backend, job)
    settles = [k for k, _, _ in rows if k in ("capture", "release")]
    balance, held = backend.credits.balance(USER_A)
    if row.status in TERMINAL:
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
    else:  # only enforce_cancel ran on a job nobody asked to stop: nothing moved
        assert set(order) == {"enforce_cancel"} and row.status == "running"
        assert (balance, held) == (100, PRICE) and settles == []
    # Balance invariant: the ledger rows add up to the balance and the hold.
    assert sum(b for _, b, _ in rows) == balance - 100
    assert sum(h for _, _, h in rows) == held
