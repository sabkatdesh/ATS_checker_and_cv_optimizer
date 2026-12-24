"""POST /sessions/{id}/preview: page images for any template; the PDF only for paid tiers."""

import logging
import uuid

import pytest

from app.rendering.overflow import RenderTooLong
from app.rendering.process_pool import RenderFailed, RenderTimeout
from app.rendering.render_service import RenderBusy
from tests.fakes.backend import auth_header, fund
from tests.fakes.fake_auth import TOKEN_B, USER_A

CV = {"meta": {"full_name": "Hidden Person"}}


@pytest.fixture
def ready(backend):
    backend.templates.rows += [
        {"id": "designed-one", "tier": "designed", "is_active": True},
        {"id": "premium-one", "tier": "premium", "photo": True, "is_active": True},
    ]
    fund(backend, USER_A, 50)
    return backend


def session(backend, **cols):
    cols = {
        "status": "succeeded",
        "tailored_cv": CV,
        "paid_tier": "standard",
        "template_id": "classic",
    } | cols
    return backend.sessions.seed(USER_A, **cols)


def preview(client, sid, template_id="classic", headers=None, **body):
    return client.post(
        f"/sessions/{sid}/preview",
        json={"template_id": template_id, **body},
        headers=headers or auth_header(),
    )


def test_a_paid_tier_gets_pages_a_thumbnail_and_a_pdf(client, ready):
    r = preview(client, session(ready))
    body = r.json()
    assert r.status_code == 200 and body["watermarked"] is False
    assert body["page_count"] == len(body["pages"]) == 2 and body["pdf_url"]
    assert body["thumbnail_url"].startswith("https://") and body["template_id"] == "classic"
    assert ready.storage.signed[-1][2] == 600


def test_a_higher_tier_is_watermarked_without_a_pdf(client, ready):
    sid = session(ready)
    for template_id in ("designed-one", "premium-one"):
        body = preview(client, sid, template_id).json()
        assert body["watermarked"] is True and body["pdf_url"] is None and body["pages"]
        assert ready.render_service.calls[-1][2].watermark is True
    assert not any(k[1].endswith("cv.pdf") for k in ready.storage.objects)


def test_a_lower_tier_than_paid_is_clean(client, ready):
    sid = session(ready, paid_tier="premium")
    body = preview(client, sid, "designed-one").json()
    assert body["watermarked"] is False and body["pdf_url"]


def test_the_session_with_no_tier_counts_as_standard(client, ready):
    body = preview(client, session(ready, paid_tier=None), "designed-one").json()
    assert body["watermarked"] is True


def test_accent_and_locale_reach_the_renderer(client, ready):
    sid = session(ready)
    preview(client, sid, accent="#0F766E", locale="bn")
    req = ready.render_service.calls[-1][2]
    assert (req.accent, req.locale) == ("#0F766E", "bn")


def test_profile_defaults_are_used_when_the_request_says_nothing(client, ready):
    ready.master_profiles.upsert_default(
        USER_A,
        {
            "accent_color": "#7C2D12",
            "bangla_mode": True,
            "render_extras": {"personal_details": {"nationality": "Bangladeshi"}},
        },
    )
    preview(client, session(ready))
    req = ready.render_service.calls[-1][2]
    assert (req.accent, req.locale) == ("#7C2D12", "bn")
    assert req.extras is not None and req.extras.personal_details.nationality == "Bangladeshi"


def test_a_repeated_preview_is_a_cache_hit(client, ready):
    sid = session(ready)
    first = preview(client, sid).json()
    second = preview(client, sid).json()
    assert first["cached"] is False and second["cached"] is True
    assert first["render_id"] == second["render_id"]


def test_previewing_does_not_change_the_session_or_charge(client, ready):
    sid = session(ready)
    before = ready.credits.balance(USER_A)
    preview(client, sid, "premium-one")
    row = ready.sessions.raw(sid)
    assert (row["template_id"], row["paid_tier"]) == ("classic", "standard")
    assert ready.credits.balance(USER_A) == before


def test_another_users_session_and_bad_ids_are_404(client, ready):
    sid = session(ready)
    assert preview(client, sid, headers=auth_header(TOKEN_B)).status_code == 404
    assert preview(client, str(uuid.uuid4())).status_code == 404
    assert preview(client, "not-a-uuid").status_code == 404
    assert (
        client.post(f"/sessions/{sid}/preview", json={"template_id": "classic"}).status_code == 401
    )


@pytest.mark.parametrize("cols", [{"status": "running"}, {"tailored_cv": None}])
def test_unfinished_sessions_are_409(client, ready, cols):
    r = preview(client, session(ready, **cols))
    assert (r.status_code, r.json()["code"]) == (409, "RERENDER_UNAVAILABLE")


def test_unknown_template_and_bad_body_are_422(client, ready):
    sid = session(ready)
    assert preview(client, sid, "nope").json()["code"] == "TEMPLATE_UNKNOWN"
    assert preview(client, sid, locale="fr").status_code == 422
    assert preview(client, sid, "x" * 200).status_code == 422


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (RenderBusy(), 503, "RENDER_BUSY"),
        (RenderTooLong(9), 422, "RENDER_TOO_LONG"),
        (RenderFailed("RenderTooLong"), 422, "RENDER_TOO_LONG"),
        (RenderTimeout("t"), 502, "RENDER_FAILED"),
        (RenderFailed("ValueError"), 502, "RENDER_FAILED"),
    ],
)
def test_render_errors_map_to_constant_problems(client, ready, error, status, code):
    ready.render_service.error = error
    r = preview(client, session(ready))
    assert (r.status_code, r.json()["code"]) == (status, code)
    if status == 503:
        assert r.headers["Retry-After"] == "2"


def test_failures_never_echo_cv_text_to_the_client_or_logs(client, ready, caplog):
    caplog.set_level(logging.DEBUG)
    ready.render_service.error = RenderFailed("Hidden Person exploded")
    r = preview(client, session(ready))
    assert "Hidden Person" not in r.text and "Hidden Person" not in caplog.text
