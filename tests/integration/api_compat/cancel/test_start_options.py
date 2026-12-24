"""Deep tailoring, accent and language chosen at Start, and the coded refusals."""

import pytest

from app.services.finalize import prepare_finish
from app.services.generation import run_options
from tests.fakes.backend import auth_header, fund, start_headers
from tests.fakes.fake_auth import USER_A
from tests.integration.api_compat.cancel.world import JD


def _start(client, **body):
    return client.post(
        "/sessions/start", json={"job_description": JD} | body, headers=start_headers()
    )


def test_deep_tailoring_price_passes_and_look(client, ready, container):
    client.auto_drain = False
    r = _start(client, deep_tailoring=True, accent="#112233", locale="bn", quoted_price=11)
    assert r.status_code == 202, r.text
    row = ready.sessions.raw(r.json()["thread_id"])
    assert row["price_credits"] == 11
    assert (row["options"]["deep_tailoring"], row["options"]["accent"]) == (True, "#112233")
    assert row["options"]["locale"] == "bn"
    assert run_options(container, row["options"]).max_passes == 3
    assert run_options(container, {}).max_passes == container.settings.pipeline.max_passes


@pytest.mark.parametrize(("passes", "returned"), [(1, 3), (2, 3), (3, 0)])
def test_deep_credits_return_when_the_third_pass_did_not_run(
    client, ready, container, passes, returned
):
    client.auto_drain = False
    sid = _start(client, deep_tailoring=True).json()["thread_id"]
    ready.sessions.transition(USER_A, sid, "queued", None, "running")
    result = {
        "eligible": True,
        "tailored_cv": {"full_name": "T"},
        "domain": "tech",
        "passes": passes,
    }
    finish = prepare_finish(container, sid, result, USER_A, {})
    assert finish is not None and finish.undelivered == returned


def test_the_chosen_look_is_the_finished_look(client, ready, container):
    client.auto_drain = False
    sid = _start(client, accent="#112233", locale="bn").json()["thread_id"]
    ready.sessions.transition(USER_A, sid, "queued", None, "running")
    result = {"eligible": True, "tailored_cv": {"full_name": "T"}, "domain": "tech"}
    finish = prepare_finish(container, sid, result, USER_A, {"accent_color": "#999999"})
    assert finish is not None
    assert (finish.fields["accent"], finish.fields["locale"]) == ("#112233", "bn")


def test_an_invalid_job_post_has_a_code(client, ready):
    r = _start(client, job_description="too short")
    assert (r.status_code, r.json()["code"], r.json()["reason"]) == (400, "JD_INVALID", "GIBBERISH")


def test_a_missing_profile_has_a_code(client, backend):
    fund(backend, USER_A, 100)
    r = _start(client)
    assert (r.status_code, r.json()["code"]) == (400, "PROFILE_MISSING")


def test_a_wrong_quote_is_still_refused(client, ready):
    r = _start(client, deep_tailoring=True, quoted_price=8)
    assert (r.status_code, r.json()["code"], r.json()["price"]) == (409, "PRICE_CHANGED", 11)


def test_an_unknown_locale_is_refused(client, ready):
    assert _start(client, locale="fr").status_code == 422
    assert client.get("/sessions", headers=auth_header()).json()["sessions"] == []
