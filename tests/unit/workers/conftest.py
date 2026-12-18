import asyncio
import uuid

import pytest

from app.config.settings import AppSettings
from app.container import Container
from app.ports.jobs import JobRow
from tests.fakes.backend import FakeBackend
from tests.fakes.fake_auth import USER_A
from tests.fakes.frozen_clock import FrozenClock


@pytest.fixture
def backend() -> FakeBackend:
    return FakeBackend(clock=FrozenClock())


@pytest.fixture
def c(backend: FakeBackend) -> Container:
    return Container(AppSettings(_env_file=None, env="test"), **backend.repos())


@pytest.fixture
def job(backend: FakeBackend) -> JobRow:
    row = JobRow(
        id=str(uuid.uuid4()),
        session_id=str(uuid.uuid4()),
        user_id=USER_A,
        kind="generate",
        status="running",
        heartbeat_at=backend.clock.now(),
    )
    backend.jobs.insert(None, row)
    return row


class FakeSleep:
    """Advances the clock instead of waiting; raises CancelledError after `limit` sleeps."""

    def __init__(self, clock: FrozenClock, limit: int = 1000) -> None:
        self.clock, self.limit = clock, limit
        self.calls: list[float] = []
        self.on_sleep: list = []

    async def __call__(self, seconds: float) -> None:
        if len(self.calls) >= self.limit:
            raise asyncio.CancelledError
        self.calls.append(seconds)
        self.clock.advance(seconds)
        for hook in self.on_sleep:
            result = hook(len(self.calls))
            if asyncio.iscoroutine(result):
                await result
