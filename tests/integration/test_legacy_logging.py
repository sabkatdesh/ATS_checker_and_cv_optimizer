import logging

from tests.fakes.backend import fund, start_headers
from tests.fakes.fake_auth import USER_A
from tests.fakes.fake_renderers import FakePdfRenderer
from tests.integration.api_compat.conftest import backend, client  # noqa: F401

JD = (
    "About the role: we are hiring a senior Python engineer to join our team. "
    "Responsibilities include building backend services. Requirements: five years of experience, "
    "strong skills, remote friendly. Benefits and salary are competitive. Candidates should apply. "
) * 3


def test_pdf_failure_logs_traceback_and_fails_the_session(client, backend, caplog):  # noqa: F811
    from types import SimpleNamespace

    from app.domain.ats.schemas import AtsMatch

    FakePdfRenderer.raise_on_render = RuntimeError("render failed")
    backend.master_profiles.default[USER_A] = {
        "full_name": "Test Person",
        "email": "test@example.com",
        "education": [{"degree": "BSc"}],
    }
    backend.pipeline.next_nodes = []
    fund(backend, USER_A)
    backend.pipeline.result = {
        "eligible": True,
        "ats": AtsMatch(applies=True, score=82),
        "eligibility": SimpleNamespace(score=70),
        "tailored_cv": {"full_name": "Test Person"},
    }
    with caplog.at_level(logging.ERROR):
        r = client.post("/sessions/start", json={"job_description": JD}, headers=start_headers())
    row = backend.sessions.raw(r.json()["thread_id"])
    assert row["status"] == "failed"
    assert row.get("current_render_id") is None
    assert any(rec.exc_info for rec in caplog.records if rec.levelno >= logging.ERROR)
