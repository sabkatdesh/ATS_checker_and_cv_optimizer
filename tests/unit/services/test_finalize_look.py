"""What the finished PDF looks like stays put, and a passing fault does not change it."""

import io

from PIL import Image

from app.adapters.db.errors import DbFailure
from app.rendering.process_pool import RenderTimeout
from app.services.previews import render_request
from tests.fakes.fake_auth import USER_A
from tests.integration.jobs.runner_world import run
from tests.pipeline.helpers import persona_profile
from tests.unit.services.test_finalize_fallback import DESIGNED, _kept, _start, _world


def test_a_one_off_render_timeout_keeps_the_chosen_template():
    backend, c = _world()
    backend.render_service.fail_once[DESIGNED] = RenderTimeout()
    job = _start(c, DESIGNED, "designed", 10)
    run(c, job)
    assert backend.sessions.raw(job.session_id)["template_id"] == DESIGNED
    assert _kept(backend) == 10


def test_a_database_failure_is_not_blamed_on_the_template():
    backend, c = _world()
    backend.render_service.fail[DESIGNED] = DbFailure()
    job = _start(c, DESIGNED, "designed", 10)
    run(c, job)
    assert backend.sessions.raw(job.session_id)["status"] == "failed"
    assert [call[2].template_id for call in backend.render_service.calls] == [DESIGNED]
    assert _kept(backend) == 0


def test_a_later_preview_is_the_same_file_after_the_profile_changes():
    backend, c = _world()
    job = _start(c, "classic", "standard", 8)  # no accent saved at Start
    changed = persona_profile() | {"bangla_mode": True, "accent_color": "#abcdef"}
    backend.master_profiles.upsert_default(USER_A, changed)
    run(c, job)
    session = c.sessions.get(USER_A, job.session_id)
    template = c.templates.get_active("classic")
    assert session is not None and template is not None and session.locale == "en"
    backend.master_profiles.upsert_default(USER_A, changed | {"accent_color": "#123456"})
    request = render_request(c, USER_A, session, template, None, None, watermark=False)
    record = c.render_service.get_or_render(USER_A, job.session_id, request)
    assert record.id == backend.sessions.raw(job.session_id)["current_render_id"]


def test_a_photo_that_cannot_be_read_fails_the_run_instead_of_dropping_it():
    backend, c = _world()
    backend.templates.rows.append(
        {"id": "with-photo", "tier": "premium", "is_active": True, "photo": True}
    )
    image = io.BytesIO()
    Image.new("RGB", (600, 600), "white").save(image, "PNG")
    c.photos.upload(USER_A, image.getvalue(), None)
    for key in [k for k in backend.storage.objects if k[0] == "photos"]:
        del backend.storage.objects[key]
    job = _start(c, "with-photo", "premium", 12)
    run(c, job)
    assert backend.sessions.raw(job.session_id)["status"] == "failed"
    assert _kept(backend) == 0
