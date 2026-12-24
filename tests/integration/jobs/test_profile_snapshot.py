"""A run uses the profile as it was at Start, and keeps what later review needs."""

import asyncio
import uuid

from app.domain.jd.meta import normalise_jd
from app.ports.credits import NewSession
from app.services.evidence import Evidence
from app.services.job_start import start_generation
from tests.fakes.fake_auth import USER_A
from tests.fakes.fake_renderers import FakePdfRenderer
from tests.integration.jobs.runner_world import PRICE, run, script, world
from tests.integration.jobs.test_runner import _answer
from tests.pipeline.helpers import persona_jd_text, persona_profile, tech_jd

THEN, NOW = "#111111", "#999999"


def _start(c, source_cv: dict, **options):
    sid = str(uuid.uuid4())
    new = NewSession(
        user_id=USER_A,
        session_id=sid,
        jd_text=persona_jd_text(),
        source_cv=source_cv,
        options={"cover_letter": False, **options},
        template_id="classic",
        paid_tier="standard",
        price_credits=PRICE,
    )
    result = asyncio.run(start_generation(c, USER_A, new, PRICE, f"key-{sid}"))
    job = c.jobs.get_any(result.job_id)
    assert job is not None
    return job


def _expected_jd():
    return normalise_jd(tech_jd(), persona_jd_text())


def test_run_uses_profile_as_it_was_at_start(monkeypatch):
    backend, c = world(script())
    snapshot = {**persona_profile(), "accent_color": THEN}
    job = _start(c, snapshot)
    edited = {**snapshot, "full_name": "Changed Later", "accent_color": NOW}
    backend.master_profiles.upsert_default(USER_A, edited)
    seen = []
    real = c.pipeline.arun

    async def spy(**kwargs):
        seen.append(kwargs["profile"])
        return await real(**kwargs)

    monkeypatch.setattr(c.pipeline, "arun", spy)
    run(c, job)
    assert [p["full_name"] for p in seen] == ["Rafi Example"]
    assert FakePdfRenderer.calls[0][2]["accent_color"] == THEN  # the PDF too, not only the model


def test_finish_saves_title_company_scores_and_evidence():
    backend, c = world(script())
    job = _start(c, persona_profile())
    run(c, job)
    row = backend.sessions.raw(job.session_id)
    jd = _expected_jd()
    assert jd.job_title and row["jd_title"] == jd.job_title
    assert row["jd_company"] == jd.company_name
    assert isinstance(row["score_before"], int) and isinstance(row["score_after"], int)
    evidence = Evidence.model_validate(row["evidence"])
    assert evidence.jd.job_title == jd.job_title and evidence.ats is not None
    assert evidence.answers is None or evidence.answers.is_empty  # nothing was asked
    assert row["ai_cv"] == row["tailored_cv"] and row["ai_cv"]


def test_evidence_keeps_the_answers():
    backend, c = world(script(questions=True))
    job = _start(c, persona_profile())
    run(c, job)
    seq = _answer(backend, c, job, "I run Kubernetes clusters")
    run(c, job, "resume", seq)
    evidence = Evidence.model_validate(backend.sessions.raw(job.session_id)["evidence"])
    assert evidence.answers is not None
    assert "Kubernetes" in evidence.answers.model_dump_json()


def test_title_is_saved_when_the_run_pauses_for_questions():
    backend, c = world(script(questions=True))
    job = _start(c, persona_profile())
    run(c, job)
    row = backend.sessions.raw(job.session_id)
    assert row["status"] == "awaiting_input"
    assert row["jd_title"] == _expected_jd().job_title
    assert row["jd_company"] == _expected_jd().company_name


def test_failed_render_still_saves_the_title():
    backend, c = world(script())
    job = _start(c, persona_profile())
    FakePdfRenderer.raise_on_render = RuntimeError("boom")
    run(c, job)
    row = backend.sessions.raw(job.session_id)
    assert row["status"] == "failed" and row["jd_title"] == _expected_jd().job_title
    assert "evidence" not in row
    FakePdfRenderer.raise_on_render = None
