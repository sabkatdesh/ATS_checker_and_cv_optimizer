"""POST /sessions/{id}/cover-letter saves the text and makes its PDF again."""

import io

from pypdf import PdfReader

from app.ports.blob_storage import RENDERS_BUCKET
from app.rendering.cover_letter_pdf import CoverLetterService
from app.rendering.process_pool import RenderTimeout
from tests.fakes.backend import auth_header
from tests.fakes.fake_auth import USER_A
from tests.fakes.fake_renderers import FakeCoverLetterRenderer

TEXT = "Dear Hiring Manager,\n\nI rewrote this <b>opening</b> myself.\n\nSincerely,\nTest Person"


def _session(backend, **cols):
    row = {"status": "succeeded", "tailored_cv": {"full_name": "Test Person"}} | cols
    return backend.sessions.seed(USER_A, **row)


def _save(client, sid, text=TEXT):
    return client.post(f"/sessions/{sid}/cover-letter", json={"text": text}, headers=auth_header())


def _pdf(backend, sid):
    path = backend.sessions.get(USER_A, sid).cover_letter_pdf_path
    return backend.storage.objects[(RENDERS_BUCKET, path)][0]


def test_the_saved_text_is_in_the_pdf_literally_and_once(client, backend, monkeypatch):
    real = CoverLetterService()
    monkeypatch.setattr(FakeCoverLetterRenderer, "render_to_pdf", real.render_to_pdf)
    sid = _session(backend)
    body = _save(client, sid).json()
    assert (body["has_pdf"], body["page_count"]) == (True, 1)
    words = "".join(p.extract_text() for p in PdfReader(io.BytesIO(_pdf(backend, sid))).pages)
    assert "<b>opening</b>" in words and words.count("Test Person") == 1
    assert backend.sessions.raw(sid)["cover_letter_text"] == TEXT


def test_a_failed_render_saves_nothing(client, backend):
    sid = _session(backend, cover_letter_text="Old")
    FakeCoverLetterRenderer.raise_on_render = RenderTimeout()
    reply = _save(client, sid)
    assert (reply.status_code, reply.json()["code"]) == (502, "LETTER_RENDER_FAILED")
    assert backend.sessions.raw(sid)["cover_letter_text"] == "Old"
    assert not backend.storage.objects


def test_empty_long_and_unfinished_are_refused(client, backend):
    sid = _session(backend)
    for text, code in (("  \u200b ", "LETTER_EMPTY"), ("x" * 6001, "LETTER_TOO_LONG")):
        reply = _save(client, sid, text)
        assert (reply.status_code, reply.json()["code"]) == (422, code)
    running = backend.sessions.seed(USER_A, status="running")
    reply = _save(client, running)
    assert (reply.status_code, reply.json()["code"]) == (409, "SESSION_NOT_FINISHED")
