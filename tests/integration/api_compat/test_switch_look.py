"""A template switch keeps the look that was previewed."""

from app.rendering.render_service import RenderBusy
from tests.fakes.backend import auth_header, fund, start_headers
from tests.fakes.fake_auth import USER_A


def _session(backend):
    backend.templates.rows.append({"id": "designed-one", "tier": "designed", "is_active": True})
    fund(backend, USER_A, 100)
    return backend.sessions.seed(
        USER_A,
        status="succeeded",
        tailored_cv={"full_name": "Test Person"},
        paid_tier="standard",
        template_id="classic",
        accent="#112233",
        locale="en",
    )


def _switch(client, sid, headers=None, **body):
    return client.post(f"/sessions/{sid}/template", json=body, headers=headers or start_headers())


def test_the_pdf_uses_the_previewed_accent_and_locale(client, backend):
    sid = _session(backend)
    look = {"template_id": "designed-one", "accent": "#445566", "locale": "bn"}
    assert _switch(client, sid, **look).status_code == 200
    clean = [r for _, _, r in backend.render_service.calls if not r.watermark]
    assert (clean[-1].accent, clean[-1].locale) == ("#445566", "bn")
    row = backend.sessions.raw(sid)
    assert (row["accent"], row["locale"], row["template_id"]) == ("#445566", "bn", "designed-one")


def test_a_new_accent_on_the_same_template_is_free(client, backend):
    sid = _session(backend)
    reply = _switch(client, sid, template_id="classic", accent="#445566")
    assert (reply.json()["charged"], backend.sessions.raw(sid)["accent"]) == (0, "#445566")


def test_one_key_with_another_look_is_refused(client, backend):
    sid = _session(backend)
    headers = start_headers()
    _switch(client, sid, headers, template_id="classic", accent="#445566")
    reply = _switch(client, sid, headers, template_id="classic", accent="#778899")
    assert reply.json()["code"] == "IDEMPOTENCY_MISMATCH"


def test_a_busy_renderer_is_503_and_a_retry_charges_once(client, backend):
    sid = _session(backend)
    backend.render_service.fail_clean = RenderBusy()
    reply = _switch(client, sid, template_id="designed-one")
    assert (reply.status_code, reply.json()["code"]) == (503, "RENDER_BUSY")
    backend.render_service.fail_clean = None
    again = _switch(client, sid, template_id="designed-one")
    assert (again.status_code, again.json()["charged"]) == (200, 0)
    charged = [r for r in backend.credits.ledger_rows if r["kind"] == "tier_upgrade"]
    assert len(charged) == 1, backend.credits.ledger_rows


def test_history_lists_the_switched_thumbnail(client, backend):
    sid = _session(backend)
    _switch(client, sid, template_id="designed-one")
    [item] = client.get("/sessions", headers=auth_header()).json()["sessions"]
    assert item["thumbnail_url"].split("?")[0].endswith("/thumb.webp")
