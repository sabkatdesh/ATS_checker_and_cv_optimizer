"""The download lock must not open because the run's summary could not be archived."""

from app.domain.trust.report import TrustReport
from app.main import create_app
from tests.fakes.backend import auth_header
from tests.fakes.fake_auth import USER_A
from tests.fakes.job_worker import JobClient
from tests.integration.api_compat.review_world import seed_finished
from tests.integration.jobs.runner_world import world


def _setup():
    backend, c = world({})
    sid = seed_finished(backend)
    return backend, c, JobClient(create_app(c), raise_server_exceptions=False), sid


def _get(client, sid, what):
    return client.get(f"/sessions/{sid}/{what}", headers=auth_header())


def test_the_report_saved_on_the_session_is_enough():
    backend, c, client, sid = _setup()
    report = c.sessions.get(USER_A, sid).pipeline_summary["trust_report"]
    c.sessions.update(USER_A, sid, trust_report=report, pipeline_summary=None)

    result = _get(client, sid, "result").json()

    assert TrustReport.model_validate(report).unsupported_claims
    assert result["trust"]["claims"] and result["can_download"] is False


def test_with_no_report_at_all_a_save_does_not_unlock_the_download():
    backend, c, client, sid = _setup()
    c.sessions.update(USER_A, sid, pipeline_summary=None)

    saved = client.patch(
        f"/sessions/{sid}/review",
        json={"rev": 0, "lines": {}, "claims": {}},
        headers=auth_header(),
    )

    assert saved.status_code == 200 and saved.json()["can_download"] is False
    assert c.sessions.get(USER_A, sid).open_claims == 1
    assert _get(client, sid, "download").status_code == 409
