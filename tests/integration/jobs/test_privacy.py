"""No CV or JD text, answer, token, DSN or exception text leaves through events, logs, errors.

Every scenario runs on inputs full of canaries, and every injected error quotes them. The
question texts are the one content a job event may carry; here they are plain, so not even a
`question` event may hold a canary.
"""

import re
import threading
import time
from urllib.parse import quote

import psycopg
import pytest
from pydantic import ValidationError

from app.config.settings import ObsSettings
from app.domain.jobs.events import ErrorData
from app.ports.llm_errors import LLMRefused, LLMUnavailable
from app.ports.progress import BusUnavailable
from app.ports.queue import QueueUnavailable
from tests.fakes.fake_auth import TOKEN_B
from tests.fakes.fake_renderers import FakePdfRenderer
from tests.fakes.sentry_capture import PII_DEPRECATION
from tests.integration.jobs.cancel_world import claim
from tests.integration.jobs.privacy_world import (
    ANSWER_TEXT,
    CANARIES,
    CV_TEXT,
    EMAIL,
    FAILURE,
    Leaks,
    araising,
    assert_clean,
    imported_profile,
    raising,
    seeded_steps,
    variants,
)
from tests.integration.jobs.reaper_world import reap_once
from tests.integration.jobs.runner_world import script
from tests.pipeline.scripted_gateway import Hang

pytestmark = pytest.mark.filterwarnings(PII_DEPRECATION)
UNKNOWN_ID = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a05"


def _happy(leaks: Leaks) -> None:
    s = leaks.scene("happy")
    job = s.start_job()
    s.tc.drain()
    assert s.job(job.id).status == "succeeded"
    assert "event: done" in s.replay(job)
    refused = s.call("POST", f"/jobs/{job.id}/cancel")
    assert (refused.status_code, refused.json()["code"]) == (409, "JOB_NOT_CANCELLABLE")
    for method, path in (("GET", ""), ("GET", "/events"), ("POST", "/cancel")):
        assert s.call(method, f"/jobs/{job.id}{path}", token=TOKEN_B).status_code == 404
        assert s.call(method, f"/jobs/{job.id}{path}", token=None).status_code == 401
        for wrong_id in (EMAIL, quote(EMAIL, safe="")):
            assert s.call(method, f"/jobs/{wrong_id}{path}").status_code == 404


def _failed(leaks: Leaks) -> None:
    """The provider, the graph, the renderer and the event bus fail, each quoting the inputs."""
    errors = {
        "CONTENT_REFUSED": LLMRefused(FAILURE),
        "LLM_UNAVAILABLE": LLMUnavailable(FAILURE),
        "INTERNAL": RuntimeError(FAILURE),
        "RENDER_FAILED": None,
    }
    for code, error in errors.items():
        s = leaks.scene(f"failed {code}", seeded_steps(rewrite=[error]) if error else None)
        s.c.bus.publish = araising(BusUnavailable(FAILURE))  # type: ignore[method-assign]
        FakePdfRenderer.raise_on_render = None if error else RuntimeError(FAILURE)
        job = s.start_job()
        s.tc.drain()
        FakePdfRenderer.raise_on_render = None
        assert (s.job(job.id).status, s.job(job.id).error_code) == ("failed", code)
        assert "event: error" in s.replay(job)


def _cancelled(leaks: Leaks) -> None:
    s = leaks.scene("cancelled", seeded_steps(rewrite=[Hang(30)]))
    s.c.bus.set_cancel = araising(BusUnavailable(FAILURE))  # type: ignore[method-assign]
    s.c.bus.is_cancelled = araising(BusUnavailable(FAILURE))  # type: ignore[method-assign]
    job = s.start_job()
    worker = threading.Thread(target=s.tc.drain)
    worker.start()
    deadline = time.monotonic() + 10
    while s.job(job.id).refund_progress != "rewrite_started" and time.monotonic() < deadline:
        time.sleep(0.01)
    assert s.call("POST", f"/jobs/{job.id}/cancel").status_code == 202
    worker.join(15)
    assert s.job(job.id).status == "cancelled"
    assert "event: cancelled" in s.replay(job)


def _imports(leaks: Leaks) -> None:
    s = leaks.scene("import")
    s.backend.llm.push("profile_import", imported_profile())
    s.backend.llm.push("profile_import", LLMRefused(FAILURE), RuntimeError(FAILURE))
    done, refused, broken = s.import_job(), s.import_job(), s.import_job()
    s.tc.drain()
    path = f"/profile/import/{done.id}/result"
    assert CV_TEXT in s.call("GET", path, holds_cv=True).json()["profile"]["professional_summary"]
    assert s.call("GET", path).status_code == 410  # taken once: the row's result is cleared
    for job, code in ((refused, "CONTENT_REFUSED"), (broken, "INTERNAL")):
        assert s.job(job.id).error_code == code
        assert s.call("GET", f"/profile/import/{job.id}/result").status_code in (422, 503)
    for job in (done, refused, broken):
        s.replay(job)


def _answered(leaks: Leaks) -> None:
    s = leaks.scene("answered", {**script(questions=True), **_seeded_only()})
    job = s.start_job()
    s.tc.drain()
    assert s.job(job.id).status == "awaiting_input"
    reply = {"answers": {"q1": ANSWER_TEXT}}
    assert s.call("POST", f"/sessions/{job.session_id}/reply", json=reply).status_code == 200
    s.tc.drain()
    assert s.job(job.id).status == "succeeded"
    assert "event: question" in s.replay(job)
    late = s.call("POST", f"/sessions/{job.session_id}/reply", json={"user_qna": ANSWER_TEXT})
    assert late.status_code in (400, 409)


def _seeded_only() -> dict:
    steps = seeded_steps()
    return {step: steps[step] for step in ("jd_extract", "rewrite")}


def _reaped(leaks: Leaks) -> None:
    s = leaks.scene("reaped")
    job = s.start_job()
    for reaped in ("requeued", "worker_lost"):
        claim(s.backend, s.c, s.job(job.id))
        s.backend.clock.advance(120)
        assert reap_once(s.c).counts[reaped] == 1
    assert s.job(job.id).error_code == "WORKER_LOST"
    s.replay(job)

    s = leaks.scene("expired", {**script(questions=True), **_seeded_only()})
    job = s.start_job()
    s.tc.drain()
    s.backend.clock.advance(48 * 3600 + 1)
    reap_once(s.c)
    assert s.job(job.id).status == "expired"
    s.replay(job)


def _refused(leaks: Leaks) -> None:
    """Every refusal of the API, with the error behind it quoting the inputs."""
    s = leaks.scene("limits")
    s.start()
    assert s.start(429).json()["code"] == "CONCURRENCY_LIMIT"
    for _ in range(9):
        s.import_job()
    r = s.call("POST", "/profile/import-cv", json={"cv_text": CV_TEXT})
    assert (r.status_code, r.json()["code"]) == (429, "RATE_LIMITED")
    s.call("POST", "/profile/import-cv", json={"cv_text": [CV_TEXT]})
    malformed = s.call("POST", "/profile/import-cv", content=CV_TEXT)
    assert malformed.status_code == 422
    while (r := s.call("GET", f"/jobs/{UNKNOWN_ID}")).status_code == 404:
        pass
    assert (r.status_code, r.json()["code"]) == (429, "RATE_LIMITED")

    s = leaks.scene("down")
    s.c.queue.ping = araising(QueueUnavailable(FAILURE))  # type: ignore[method-assign]
    assert s.start(503).json()["code"] == "QUEUE_UNAVAILABLE"
    for error, status in ((psycopg.OperationalError(FAILURE), 503), (RuntimeError(FAILURE), 500)):
        s.backend.jobs.get = raising(error)  # type: ignore[method-assign]
        assert s.call("GET", f"/jobs/{UNKNOWN_ID}").status_code == status


SCENARIOS = (_happy, _failed, _cancelled, _imports, _answered, _reaped, _refused)


def test_no_canaries_in_events_logs_errors(leaks):
    for scenario in SCENARIOS:
        scenario(leaks)
    leaks.assert_nothing_leaked()
    # The channels were live: each one saw the runs it is checked for.
    assert {e.type for _, e in leaks.events()} == {
        *("stage", "progress", "question", "warning"),
        *("cancelling", "cancelled", "done", "error"),
    }
    statuses = {r.status_code for _, r in leaks.replies}
    assert statuses >= {200, 202, 401, 404, 409, 410, 422, 429, 500, 503}
    assert {
        *("http.request", "request.unhandled", "request.db_error"),
        *("pipeline.step_failed", "job.failed", "job.cancelled", "job.worker_lost"),
        *("profile_import.failed", "job.cancel_flag_failed", "job_event_publish_failed"),
    } <= leaks.log_events()
    assert any("exception" in e for e in leaks.sentry)
    assert any(e.get("tags", {}).get("alert") == "job.worker_lost" for e in leaks.sentry)


def test_error_events_have_codes_only(leaks):
    for scenario in (_failed, _imports, _reaped):
        scenario(leaks)
    errors = [(s, e) for s, e in leaks.events() if e.type == "error"]
    codes = {"CONTENT_REFUSED", "LLM_UNAVAILABLE", "INTERNAL", "RENDER_FAILED"}
    assert {e.payload["code"] for _, e in errors} == codes | {"WORKER_LOST", "EXPIRED"}
    for scene, event in errors:
        code, refund = event.payload["code"], event.payload["refund"]
        assert event.payload == {
            "code": code,
            "message_key": f"error.{code.lower()}",
            "refund": refund,
        }
        assert re.fullmatch(r"[A-Z_]+", code)
        assert refund is None or all(type(v) is int for v in refund.values())
        assert scene.job(event.job_id).error_code in (code, None)
    with pytest.raises(ValidationError):  # nowhere to put a message
        ErrorData(code="INTERNAL", message_key="error.internal", detail="text")  # type: ignore[call-arg]


@pytest.mark.parametrize("canary", CANARIES)
def test_the_sweep_catches_every_canary(canary):
    for leaked in variants(canary):
        with pytest.raises(AssertionError):
            assert_clean("log", f"before {leaked.upper()} after")


def test_the_default_log_level_is_the_one_swept():
    assert ObsSettings().log_level == "INFO"
