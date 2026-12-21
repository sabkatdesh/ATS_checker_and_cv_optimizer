"""The pipeline end to end on the real container, router and fake provider: no network."""

import asyncio
import json
import socket
from decimal import Decimal
from pathlib import Path

import pytest

from app.config.settings import AppSettings
from app.container import Container
from app.domain.cv.rewrite import RewrittenCV
from app.main import create_app
from app.pipeline.state import RunOptions
from app.services.profile_import import import_profile
from tests.fakes.backend import FakeBackend, auth_header, fund, start_headers
from tests.fakes.fake_auth import USER_A
from tests.fakes.fake_renderers import FakeCoverLetterRenderer, FakePdfRenderer
from tests.fakes.job_worker import JobClient

_LOOPBACK = {"127.0.0.1", "::1", "localhost"}
_PROFILE = Path(__file__).resolve().parents[1] / "fixtures" / "profiles" / "jane_example.json"


def _profile() -> dict:
    """The saved profile behind the fake provider's canned rewrite (Jane Example)."""
    return json.loads(_PROFILE.read_text(encoding="utf-8"))


JD = (
    "About the role: we are hiring a senior Python engineer to join our team. "
    "Responsibilities include building backend services. Requirements: five years of experience, "
    "strong skills, remote friendly. Benefits and salary are competitive. Candidates should apply. "
) * 3


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    real_connect = socket.socket.connect

    def guarded(self: socket.socket, address: object) -> None:
        # asyncio's self-pipe on Windows is a loopback socketpair; anything else is a leak.
        if isinstance(address, tuple) and address and address[0] in _LOOPBACK:
            return real_connect(self, address)  # type: ignore[arg-type]
        raise AssertionError("offline pipeline tests must not open network connections")

    monkeypatch.setattr(socket.socket, "connect", guarded)


@pytest.fixture
def container() -> Container:
    FakePdfRenderer.calls.clear()
    FakePdfRenderer.raise_on_render = None
    FakeCoverLetterRenderer.calls.clear()
    FakeCoverLetterRenderer.raise_on_render = None
    backend = FakeBackend()
    fund(backend, USER_A)
    return Container(
        AppSettings(_env_file=None, env="test", llm={"default_provider": "fake"}),
        **backend.repos(),
        pdf_factory=FakePdfRenderer,
        cover_letter_factory=FakeCoverLetterRenderer,
    )


def _run(c: Container, tid: str = "t1", options: RunOptions | None = None) -> None:
    c.pipeline.run(
        job_description=JD,
        profile=_profile(),
        thread_id=tid,
        options=options or RunOptions(),
    )


COVER = RunOptions(cover_letter=True, cover_letter_tone="formal", cover_letter_length="short")
STEPS = {
    "jd_extract",
    "eligibility",
    "gap_questions",
    "rewrite",
    "verify_claims",
    "cover_letter",
}


def test_full_pipeline_runs_offline_on_fake_provider(container):
    _run(container)
    state = container.pipeline.get_state("t1")
    assert state["next"] == ["await_answers"]
    assert state["interrupt"]["type"] == "gap_questions"
    final = container.pipeline.resume("t1", "I have used Kubernetes for two years.")
    assert isinstance(final["tailored_cv"], RewrittenCV)
    assert final["passes"] >= 1
    assert final["ats"] is not None
    assert container.pipeline.get_state("t1")["next"] == []


def test_cover_letter_path_offline(container):
    _run(container, options=COVER)
    final = container.pipeline.resume("t1", "answers")
    assert final["cover_letter"] is not None
    assert final["cover_letter"].opening_paragraph.startswith("Cutting document processing")


def test_usage_records_cover_every_pipeline_step(container):
    _run(container, options=COVER)
    container.pipeline.resume("t1", "answers")
    asyncio.run(import_profile(container.llm, container.prompts, "x" * 120))
    recs = container.usage_sink.records()  # type: ignore[attr-defined]
    assert {r.prompt_id for r in recs} == STEPS | {"profile_import"}
    assert all(r.provider == "fake" and r.status == "ok" for r in recs)
    assert all(r.cost_usd == Decimal(0) for r in recs)
    assert all(r.step == r.prompt_id for r in recs)


def test_api_start_and_reply_offline(container):
    container.master_profiles.upsert_default(USER_A, _profile())
    # The in-process worker runs each queued job (JobRunner) after the request.
    client = JobClient(create_app(container), raise_server_exceptions=False)
    r = client.post("/sessions/start", json={"job_description": JD}, headers=start_headers())
    assert r.status_code == 202
    tid = r.json()["thread_id"]
    status = client.get(f"/sessions/{tid}/status", headers=auth_header()).json()
    assert status["status"] == "awaiting_hitl"
    r = client.post(f"/sessions/{tid}/reply", json={"user_qna": "answers"}, headers=auth_header())
    assert r.status_code == 200
    r = client.get(f"/sessions/{tid}/status", headers=auth_header())
    assert r.status_code == 200
    assert r.json()["status"] == "complete"
    assert r.json()["pdf_url"]
    assert r.json()["pipeline"]["jd"]["title"] == "Backend Engineer"
    # A finished thread keeps its summary on the row and its checkpoints are dropped.
    row = container.sessions.get(USER_A, tid)
    assert row is not None and row.pipeline_summary["jd"]["title"] == "Backend Engineer"
    assert container.pipeline.get_state(tid)["values"] == {}
    assert FakePdfRenderer.calls
    job = container.jobs.for_session(USER_A, tid)
    # One job across the pause: it asked its question, was resumed and succeeded; the resume
    # starts a fresh attempts budget, so this is the first claim since the reply.
    assert job is not None and (job.status, job.attempt) == ("succeeded", 1)
    types = [e.type for e in container.job_events.after(job.id, 0)]
    assert "question" in types and types[-1] == "done"


def test_profile_import_offline(container):
    client = JobClient(create_app(container), raise_server_exceptions=False)
    started = client.post("/profile/import-cv", json={"cv_text": "x" * 150}, headers=auth_header())
    assert started.status_code == 202
    job_id = started.json()["job_id"]
    r = client.get(f"/profile/import/{job_id}/result", headers=auth_header())
    assert r.status_code == 200
    assert r.json()["profile"]["meta"]["full_name"] == "Jane Example"
