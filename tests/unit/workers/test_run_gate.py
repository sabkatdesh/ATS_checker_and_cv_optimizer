"""RunGate: at most max_runs heavy runs at once, and never a held Arq slot while waiting."""

import asyncio
from functools import partial

import pytest
from arq.worker import Retry

from app.workers.run_gate import RunGate


class Work:
    """Counts how many bodies run at the same time."""

    def __init__(self) -> None:
        self.running = self.peak = self.done = 0
        self.release = asyncio.Event()

    async def __call__(self) -> None:
        self.running += 1
        self.peak = max(self.peak, self.running)
        await self.release.wait()
        self.running -= 1
        self.done += 1


async def _deliver(gate: RunGate, job_id: str, work: Work) -> int:
    """Deliver again after each Retry, as Arq does. Returns how often it was put back."""
    bounced = 0
    while True:
        try:
            await gate.run(job_id, 1, work)
            return bounced
        except Retry:
            bounced += 1
            await asyncio.sleep(0.01)


def test_at_most_max_runs_heavy_runs_at_once():
    async def main() -> None:
        gate, work = RunGate(2), Work()
        tasks = [asyncio.create_task(_deliver(gate, f"job-{i}", work)) for i in range(5)]
        await asyncio.sleep(0.05)
        assert work.running == 2
        work.release.set()
        bounced = await asyncio.wait_for(asyncio.gather(*tasks), 5)
        assert (work.peak, work.done) == (2, 5)
        assert sorted(b > 0 for b in bounced) == [False, False, True, True, True]

    asyncio.run(main())


def test_a_full_gate_gives_the_arq_slot_back_at_once():
    """Waiting inside the slot would leave the reaper and enforce_cancel none."""

    async def main() -> None:
        gate, work = RunGate(1), Work()
        first = asyncio.create_task(gate.run("job-1", 1, work))
        await asyncio.sleep(0)
        with pytest.raises(Retry) as retry:
            await asyncio.wait_for(gate.run("job-2", 1, work), 0.5)
        assert retry.value.defer_score is not None and retry.value.defer_score > 0
        assert gate.unfinished() == [("job-1", 1)]
        work.release.set()
        await first
        assert gate.unfinished() == []

    asyncio.run(main())


def test_a_failed_run_frees_its_slot():
    async def boom() -> None:
        raise RuntimeError

    async def main() -> None:
        gate, work = RunGate(1), Work()
        with pytest.raises(RuntimeError):
            await gate.run("job-1", 1, boom)
        work.release.set()
        await gate.run("job-2", 1, work)
        assert work.done == 1 and gate.unfinished() == []

    asyncio.run(main())


def test_an_interrupted_run_is_remembered_and_a_draining_gate_starts_nothing():
    async def main() -> None:
        gate, work = RunGate(1), Work()
        run = asyncio.create_task(partial(gate.run, "job-1", 3, work)())
        await asyncio.sleep(0)
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run
        assert gate.unfinished() == [("job-1", 3)]
        gate.drain()
        await asyncio.wait_for(gate.run("job-2", 1, work), 0.5)
        assert work.peak == 1  # job-2 never ran

    asyncio.run(main())
