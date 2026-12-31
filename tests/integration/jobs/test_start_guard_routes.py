"""A paused start creates no job and holds no credits."""

import asyncio
from typing import Any

import httpx
import pytest

from app.container import Container
from app.ports.jobs import JobRow
from app.services.job_finish import finish_failed
from tests.fakes.backend import FakeBackend, start_headers
from tests.fakes.fake_auth import USER_A
from tests.integration.jobs.test_start import JD, _app, backend  # noqa: F401


def _post(app: Any, path: str, body: dict[str, Any]) -> httpx.Response:
    async def main() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
            return await http.post(path, json=body, headers=start_headers())

    return asyncio.run(main())


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/sessions/start", {"job_description": JD}),
        ("/profile/import-cv", {"cv_text": "Engineer. " * 20}),
    ],
)
def test_a_paused_start_holds_nothing(backend: FakeBackend, path, body) -> None:  # noqa: F811
    app = _app(backend)
    app.state.container.ops.set_flag("generation", False, {})
    before = backend.credits.balance(USER_A)
    reply = _post(app, path, body)
    assert reply.status_code == 503, reply.text
    assert reply.json()["code"] == "GENERATION_PAUSED"
    assert "credits are safe" in reply.json()["detail"]
    assert backend.credits.balance(USER_A) == before
    assert backend.jobs.rows == {}


def test_a_spend_pause_says_when_to_return(backend: FakeBackend) -> None:  # noqa: F811
    app = _app(backend)
    c: Container = app.state.container
    c.ops.add_spend(c.job_clock.now(), 100)  # type: ignore[attr-defined]
    reply = _post(app, "/sessions/start", {"job_description": JD})
    assert reply.status_code == 503
    assert int(reply.headers["retry-after"]) > 0


def test_a_run_that_fails_on_credentials_pauses_new_starts(
    backend: FakeBackend,  # noqa: F811
) -> None:
    app = _app(backend)
    c: Container = app.state.container
    assert _post(app, "/sessions/start", {"job_description": JD}).status_code == 202
    job: JobRow = next(iter(backend.jobs.rows.values()))
    asyncio.run(finish_failed(c, job, "LLM_AUTH"))
    assert c.start_guard.check().reason == "llm_blocked"
