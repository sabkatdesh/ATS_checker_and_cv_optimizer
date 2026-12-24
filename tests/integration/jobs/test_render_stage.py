"""The stages a person watches: no letter step unless ordered, and the PDF step at the end."""

from app.domain.sessions.status import legacy_status
from tests.integration.jobs.runner_world import run, script, start, world


def _stages(backend, job) -> tuple[list[str], list[int]]:
    events = backend.job_events.after(job.id, 0, 500)
    stages = [e.payload["stage"] for e in events if e.type == "stage"]
    return stages, [e.payload["pct"] for e in events if e.type == "progress"]


def test_no_letter_stage_without_a_letter():
    backend, c = world(script())
    job = start(c)
    run(c, job)
    stages, pcts = _stages(backend, job)
    assert stages == ["analysis", "questions", "rewrite", "verify", "render"]
    assert pcts == sorted(set(pcts)) and pcts[-1] == 95


def test_an_unknown_session_status_is_never_passed_through():
    assert legacy_status("something_new", None) == "running"
    assert legacy_status("awaiting_input", "something_new") == "running"
    assert legacy_status("expired", None) == "expired"
