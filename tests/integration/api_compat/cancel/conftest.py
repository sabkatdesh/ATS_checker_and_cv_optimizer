"""Fixtures for the cancel tests: a frozen clock (the hard stop is deferred), a funded user."""

import pytest

from tests.fakes.backend import FakeBackend, fund
from tests.fakes.fake_auth import USER_A
from tests.fakes.fake_renderers import FakeCoverLetterRenderer, FakePdfRenderer
from tests.fakes.frozen_clock import FrozenClock


@pytest.fixture
def backend() -> FakeBackend:
    FakePdfRenderer.calls.clear()
    FakePdfRenderer.raise_on_render = None
    FakeCoverLetterRenderer.calls.clear()
    FakeCoverLetterRenderer.raise_on_render = None
    return FakeBackend(clock=FrozenClock())


@pytest.fixture
def ready(backend):
    backend.master_profiles.upsert_default(
        USER_A,
        {"full_name": "Test Person", "email": "t@example.com", "education": [{"degree": "BSc"}]},
    )
    fund(backend, USER_A, 100)
    return backend


@pytest.fixture
def container(client):
    return client.app.state.container
