"""A template that cannot render falls back to Classic, and the money follows."""

import asyncio
import uuid

import pytest

from app.adapters.llm.fake import DEFAULT_DIR
from app.domain.cv.cover_letter import CoverLetterStructured
from app.ports.blob_storage import StorageError
from app.ports.credits import NewSession
from app.rendering.overflow import RenderTooLong
from app.services.job_start import start_generation
from app.workers.reaper_repair import orphans
from tests.fakes.fake_auth import USER_A
from tests.fakes.fake_renderers import FakeCoverLetterRenderer
from tests.integration.jobs.runner_world import run, script, world
from tests.pipeline.helpers import persona_jd_text, persona_profile

DESIGNED, PREMIUM = "tech-sidebar", "elegant"
FUNDS = 100


def _world(**extra):
    letter = CoverLetterStructured.model_validate_json(
        (DEFAULT_DIR / "cover_letter.json").read_text("utf-8")
    )
    backend, c = world(script(cover_letter=[letter], **extra))
    backend.templates.rows += [
        {"id": DESIGNED, "tier": "designed", "is_active": True},
        {"id": PREMIUM, "tier": "premium", "is_active": True},
    ]
    FakeCoverLetterRenderer.calls.clear()
    FakeCoverLetterRenderer.raise_on_render = None
    return backend, c


def _start(c, template_id: str, tier: str, price: int, **options):
    sid = str(uuid.uuid4())
    new = NewSession(
        user_id=USER_A,
        session_id=sid,
        jd_text=persona_jd_text(),
        source_cv=persona_profile(),
        options={"cover_letter": False, **options},
        template_id=template_id,
        paid_tier=tier,
        price_credits=price,
    )
    result = asyncio.run(start_generation(c, USER_A, new, price, f"key-{sid}"))
    job = c.jobs.get_any(result.job_id)
    assert job is not None
    return job


def _kept(backend) -> int:
    balance, held = backend.credits.balance(USER_A)
    assert held == 0
    return FUNDS - balance


def test_fallback_charges_classic_price():
    backend, c = _world()
    backend.render_service.fail[DESIGNED] = RuntimeError("boom")
    job = _start(c, DESIGNED, "designed", 10)
    run(c, job)
    row = backend.sessions.raw(job.session_id)
    assert (row["status"], row["template_id"], row["paid_tier"]) == (
        "succeeded",
        "classic",
        "standard",
    )
    assert row["undelivered_credits"] == 2 and _kept(backend) == 8
    assert "CLASSIC_FALLBACK" in row["pipeline_summary"]["warnings"]
    assert [call[2].template_id for call in backend.render_service.calls] == [DESIGNED, "classic"]
    assert backend.renders.rows[row["current_render_id"]]["template_id"] == "classic"


def test_fallback_with_undelivered_letter():
    backend, c = _world()
    backend.render_service.fail[PREMIUM] = RuntimeError("boom")
    FakeCoverLetterRenderer.raise_on_render = RuntimeError("letter")
    options = {"cover_letter": True, "cover_letter_tone": "formal", "cover_letter_length": "short"}
    job = _start(c, PREMIUM, "premium", 17, **options)
    run(c, job)
    FakeCoverLetterRenderer.raise_on_render = None
    assert backend.sessions.raw(job.session_id)["undelivered_credits"] == 4 + 5
    assert _kept(backend) == 8


def test_a_template_that_is_no_longer_offered_falls_back():
    backend, c = _world()
    job = _start(c, DESIGNED, "designed", 10)
    backend.templates.rows[:] = [r for r in backend.templates.rows if r["id"] != DESIGNED]
    run(c, job)
    assert backend.sessions.raw(job.session_id)["template_id"] == "classic"
    assert _kept(backend) == 8


def test_classic_is_tried_twice_and_costs_the_usual_price():
    backend, c = _world()
    real = backend.render_service.get_or_render
    seen = []

    def once_broken(user_id, session_id, req):
        seen.append(req.template_id)
        if len(seen) == 1:
            raise RuntimeError("one-off")
        return real(user_id, session_id, req)

    backend.render_service.get_or_render = once_broken
    job = _start(c, "classic", "standard", 8)
    run(c, job)
    row = backend.sessions.raw(job.session_id)
    assert seen == ["classic", "classic"] and row["status"] == "succeeded"
    assert "CLASSIC_FALLBACK" not in row["pipeline_summary"]["warnings"]
    assert row["undelivered_credits"] == 0 and _kept(backend) == 8


@pytest.mark.parametrize(
    ("error", "code"),
    [(RuntimeError("boom"), "RENDER_FAILED"), (RenderTooLong(7), "CV_TOO_LONG")],
)
def test_both_renders_fail_refunds_all(error, code):
    backend, c = _world()
    backend.render_service.error = error
    job = _start(c, DESIGNED, "designed", 10)
    run(c, job)
    row = backend.sessions.raw(job.session_id)
    assert (row["status"], row["template_id"]) == ("failed", DESIGNED)
    assert backend.jobs.rows[job.id].error_code == code
    assert _kept(backend) == 0


def test_a_storage_outage_does_not_change_the_template():
    backend, c = _world()
    backend.render_service.error = StorageError("Storage upload failed")
    job = _start(c, DESIGNED, "designed", 10)
    run(c, job)
    assert [call[2].template_id for call in backend.render_service.calls] == [DESIGNED]
    assert backend.sessions.raw(job.session_id)["status"] == "failed"
    assert _kept(backend) == 0


def test_reaper_settles_a_crashed_finish_with_the_same_amount(monkeypatch):
    backend, c = _world()
    backend.render_service.fail[DESIGNED] = RuntimeError("boom")
    real_settle = backend.credit_ops.settle

    def crash(*args, **kwargs):
        raise RuntimeError("died before settling")

    monkeypatch.setattr(backend.credit_ops, "settle", crash)
    job = _start(c, DESIGNED, "designed", 10)
    run(c, job)
    assert backend.credits.balance(USER_A) == (FUNDS, 10)  # still held
    monkeypatch.setattr(backend.credit_ops, "settle", real_settle)
    backend.clock.advance(600)
    assert asyncio.run(orphans({"c": c}))["settled"] == 1
    assert _kept(backend) == 8


def test_four_page_cv_succeeds_with_a_page_warning():
    backend, c = _world()
    backend.render_service.pages = 4
    backend.render_service.warnings = ["pages_over_target:4:2"]
    job = _start(c, "classic", "standard", 8)
    run(c, job)
    row = backend.sessions.raw(job.session_id)
    render = backend.renders.rows[row["current_render_id"]]
    assert row["status"] == "succeeded" and render["page_count"] == 4
    assert render["warnings"] == ["pages_over_target:4:2"] and _kept(backend) == 8
