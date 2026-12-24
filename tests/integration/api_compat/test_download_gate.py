"""No PDF link leaves the API while a hard claim is undecided."""

from app.ports.blob_storage import RENDERS_BUCKET
from app.rendering.render_service import RenderBusy
from tests.fakes.backend import auth_header
from tests.fakes.fake_auth import USER_A
from tests.integration.api_compat.review_world import FLAGGED, line_of, patch, result, seed_finished


def _download(client, sid, kind="cv"):
    return client.get(f"/sessions/{sid}/download?kind={kind}", headers=auth_header())


def _unlock(client, sid):
    line = line_of(result(client, sid), FLAGGED)
    patch(client, sid, 0, lines={line["id"]: {"decision": "rejected"}})


def test_download_is_blocked_until_the_claim_is_decided(client, backend):
    sid = seed_finished(backend)
    reply = _download(client, sid)
    assert (reply.status_code, reply.json()["code"], reply.json()["open"]) == (
        409,
        "CLAIMS_UNRESOLVED",
        1,
    )
    _unlock(client, sid)
    body = _download(client, sid).json()
    assert body["filename"] == "CV-Acme-Co.pdf" and "download=CV-Acme-Co.pdf" in body["url"]
    assert body["expires_in"] > 0


def test_download_is_the_previewed_file(client, backend):
    sid = seed_finished(backend)
    _unlock(client, sid)
    preview = client.post(
        f"/sessions/{sid}/preview", json={"template_id": "classic"}, headers=auth_header()
    ).json()
    url = _download(client, sid).json()["url"]
    assert url.split("?")[0] == preview["pdf_url"].split("?")[0]
    assert backend.sessions.raw(sid)["current_render_id"] == preview["render_id"]


def test_no_route_leaks_a_link_while_blocked(client, backend):
    sid = seed_finished(backend)
    rid = backend.renders.add_render(
        USER_A,
        sid,
        {
            "content_hash": "h",
            "template_id": "classic",
            "template_version": 1,
            "pdf_path": f"{USER_A}/{sid}/cv.pdf",
            "pages": [],
            "thumbnail_path": f"{USER_A}/{sid}/t.webp",
            "page_count": 1,
            "render_ms": 1,
            "warnings": [],
        },
    )
    backend.storage.put(RENDERS_BUCKET, f"{USER_A}/{sid}/cv.pdf", b"%PDF", "application/pdf")
    backend.sessions.update(USER_A, sid, current_render_id=rid)
    listed = client.get("/sessions", headers=auth_header()).json()["sessions"]
    status = client.get(f"/sessions/{sid}/status", headers=auth_header()).json()
    preview = client.post(
        f"/sessions/{sid}/preview", json={"template_id": "classic"}, headers=auth_header()
    ).json()
    assert [listed[0]["pdf_url"], status["pdf_url"], preview["pdf_url"]] == [None, None, None]


def test_an_edit_drops_the_old_pdf_link(client, backend):
    sid = seed_finished(backend, open_claims=0, current_render_id="stale")
    _unlock(client, sid)
    assert backend.sessions.raw(sid)["current_render_id"] is None


def test_no_letter_is_404(client, backend):
    reply = _download(client, seed_finished(backend), "cover_letter")
    assert (reply.status_code, reply.json()["code"]) == (404, "LETTER_NOT_FOUND")


def test_a_busy_renderer_is_503(client, backend):
    sid = seed_finished(backend, open_claims=0)
    claim = result(client, sid)["trust"]["claims"][0]
    patch(client, sid, 0, claims={claim["id"]: "kept"})
    backend.render_service.error = RenderBusy()
    reply = _download(client, sid)
    assert (reply.status_code, reply.json()["code"]) == (503, "RENDER_BUSY")
