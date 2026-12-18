import asyncio

import pytest

from app.domain.jobs.events import CancelData, DoneData, ProgressData
from app.ports.jobs import JobRow
from app.ports.progress import WireEvent
from app.services.job_events import emit
from tests.fakes.memory_jobs_repo import MemoryJobEventsRepo, MemoryJobsRepo


class _Bus:
    def __init__(self, events: MemoryJobEventsRepo, *, fail: bool = False) -> None:
        self._events = events
        self._fail = fail
        self.seen: list[tuple[WireEvent, bool]] = []

    async def publish(self, job_id: str, event: WireEvent) -> None:
        persisted = any(e.seq == event.seq for e in self._events.after(job_id, 0))
        self.seen.append((event, persisted))
        if self._fail:
            raise RuntimeError("bus down")


class _Ctx:
    def __init__(self, *, fail: bool = False) -> None:
        jobs = MemoryJobsRepo()
        jobs.rows["j1"] = JobRow(
            id="j1", session_id=None, user_id="u", kind="generate", status="running"
        )
        self.job_events = MemoryJobEventsRepo(jobs)
        self.bus = _Bus(self.job_events, fail=fail)


def test_emit_persists_before_publish() -> None:
    c = _Ctx()
    seq = asyncio.run(emit(c, "j1", "progress", ProgressData(stage="s", pct=10, message_key="m")))
    assert seq == 1
    [(event, persisted)] = c.bus.seen
    assert persisted is True
    assert (event.seq, event.type) == (1, "progress")
    assert event.data == {"stage": "s", "pct": 10, "message_key": "m"}


def test_emit_publish_failure_still_returns_seq() -> None:
    c = _Ctx(fail=True)
    assert asyncio.run(emit(c, "j1", "done", DoneData(job_id="j1"))) == 1
    assert len(c.job_events.after("j1", 0)) == 1


def test_emit_db_failure_raises_and_does_not_publish() -> None:
    c = _Ctx()
    with pytest.raises(LookupError):
        asyncio.run(emit(c, "missing", "cancelled", CancelData()))
    assert c.bus.seen == []


def test_unknown_type_rejected() -> None:
    c = _Ctx()
    with pytest.raises(ValueError, match="unknown event type"):
        asyncio.run(emit(c, "j1", "bogus", CancelData()))
    assert c.job_events.after("j1", 0) == []


def test_mismatched_model_rejected() -> None:
    c = _Ctx()
    with pytest.raises(ValueError, match="needs ProgressData"):
        asyncio.run(emit(c, "j1", "progress", DoneData(job_id="j1")))
    assert c.job_events.after("j1", 0) == []
    assert c.bus.seen == []
