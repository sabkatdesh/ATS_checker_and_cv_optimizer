"""The PDF a run hands over is the previewed one: same request, same cache entry, same bytes."""

import io

from PIL import Image
from pypdf import PdfReader

from app.config.settings import AppSettings
from app.container import Container
from app.rendering.catalog import RegistryTemplateRepo
from app.rendering.registry import load_registry
from app.rendering.render_service import RenderService
from app.services.finalize import prepare_finish
from app.services.previews import preview
from tests.fakes.backend import FakeBackend
from tests.fakes.fake_auth import USER_A
from tests.integration.jobs.runner_world import draft
from tests.pipeline.helpers import persona_profile

TEMPLATE = "bd-corporate-photo"


def _png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (400, 500), (90, 120, 160)).save(out, "PNG")
    return out.getvalue()


def _finished():
    backend = FakeBackend()
    c = Container(
        AppSettings(_env_file=None, env="test"),
        **{
            **backend.repos(),
            "templates": RegistryTemplateRepo(load_registry()),
            "render_service": RenderService(backend.storage, backend.renders, None),
        },
        pipeline=backend.pipeline,
    )
    profile = {
        **persona_profile(),
        "render_extras": {"personal_details": {"nationality": "Bangladeshi"}},
    }
    backend.master_profiles.upsert_default(USER_A, profile)
    c.photos.upload(USER_A, _png(), None)
    sid = backend.sessions.seed(
        USER_A, status="running", template_id=TEMPLATE, paid_tier="premium", price_credits=12
    )
    result = {"eligible": True, "tailored_cv": draft(), "domain": "tech"}
    finish = prepare_finish(c, sid, result, USER_A, profile)
    assert finish is not None and finish.status == "succeeded"
    fields = {k: v for k, v in finish.fields.items() if k != "extra_warnings"}
    backend.sessions.update(USER_A, sid, status="succeeded", **fields)
    return backend, c, sid


def test_generated_pdf_and_first_preview_share_one_render_id():
    backend, c, sid = _finished()
    generated = backend.sessions.raw(sid)["current_render_id"]
    first = preview(c, USER_A, sid, TEMPLATE)
    assert first.render_id == generated and first.cached is True
    assert len(backend.renders.rows) == 1


def test_photo_and_personal_details_are_in_the_generated_pdf():
    backend, c, sid = _finished()
    path = c.sessions.get(USER_A, sid).pdf_path
    data, _ = backend.storage.objects[("renders", path)]
    reader = PdfReader(io.BytesIO(data))
    assert "Bangladeshi" in "".join(page.extract_text() for page in reader.pages)
    assert len(reader.pages[0].images) >= 1
