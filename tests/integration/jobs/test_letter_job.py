"""A letter ordered for a finished CV: its own job, hold and refund."""

import asyncio
from dataclasses import replace

from app.adapters.llm.fake import DEFAULT_DIR
from app.domain.cv.cover_letter import CoverLetterStructured
from app.main import create_app
from app.ports.llm_errors import LLMUnavailable
from app.workers.reaper_repair import orphans
from app.workers.reaper_rules import stale
from app.workers.tasks.cover_letter import LetterRunner
from tests.fakes.backend import auth_header
from tests.fakes.fake_auth import TOKEN_B, USER_A
from tests.fakes.fake_renderers import FakeCoverLetterRenderer
from tests.fakes.job_worker import JobClient
from tests.integration.api_compat.review_world import seed_finished
from tests.integration.jobs.runner_world import world

PRICE = 5
BODY = {"tone": "formal", "length": "short", "quoted_price": PRICE}


def letter() -> CoverLetterStructured:
    path = DEFAULT_DIR / "cover_letter.json"
    return CoverLetterStructured.model_validate_json(path.read_text("utf-8"))


def setup(outcomes=None, **cols):
    FakeCoverLetterRenderer.calls.clear()
    FakeCoverLetterRenderer.raise_on_render = None
    backend, c = world({"cover_letter": outcomes or [letter(), letter()]})
    sid = seed_finished(backend, **cols)
    client = JobClient(create_app(c), raise_server_exceptions=False)
    client.auto_drain = False
    return backend, c, client, sid


def order(client, sid, key="order-key-1", body=None, token=None):
    headers = {**auth_header(*([token] if token else [])), "Idempotency-Key": key}
    return client.post(f"/sessions/{sid}/cover-letter/generate", json=body or BODY, headers=headers)


def balance(backend) -> tuple[int, int]:
    return backend.credits.balance(USER_A)


def status(client, sid):
    return client.get(f"/sessions/{sid}/status", headers=auth_header()).json()


def test_letter_job_charges_five_and_leaves_the_cv_alone():
    backend, c, client, sid = setup()
    before, _ = balance(backend)
    cv = c.sessions.get(USER_A, sid).tailored_cv

    reply = order(client, sid)

    assert reply.status_code == 202, reply.text
    body = reply.json()
    assert (body["price"], body["balance"]) == (PRICE, before - PRICE)
    assert status(client, sid)["letter_job"]["status"] == "queued"
    client.drain()
    row = c.sessions.get(USER_A, sid)
    assert row.status == "succeeded" and row.tailored_cv == cv
    assert row.cover_letter_text and row.cover_letter_pdf_path
    assert balance(backend) == (before - PRICE, 0)
    assert c.jobs.get_any(body["job_id"]).status == "succeeded"
    shown = status(client, sid)["letter_job"]
    assert shown["status"] == "succeeded"
    assert shown["refund"] == {"captured": PRICE, "released": 0}


def test_stop_before_it_runs_returns_all_five():
    backend, c, client, sid = setup()
    before, _ = balance(backend)
    job_id = order(client, sid).json()["job_id"]

    seen = client.get(f"/jobs/{job_id}", headers=auth_header()).json()
    stopped = client.post(f"/jobs/{job_id}/cancel", headers=auth_header())

    assert seen["refund_now"] == {"captured": 0, "released": PRICE}
    assert stopped.json()["refund"] == {"captured": 0, "released": PRICE}
    client.drain()
    assert balance(backend) == (before, 0)
    assert c.sessions.get(USER_A, sid).cover_letter_text is None
    assert c.sessions.get(USER_A, sid).status == "succeeded"


def test_model_failure_returns_all_five():
    backend, c, client, sid = setup([LLMUnavailable("down")])
    before, _ = balance(backend)
    job_id = order(client, sid).json()["job_id"]

    client.drain()

    job = c.jobs.get_any(job_id)
    assert (job.status, job.error_code) == ("failed", "LETTER_FAILED")
    assert balance(backend) == (before, 0)
    assert c.sessions.get(USER_A, sid).status == "succeeded"


def test_render_failure_returns_all_five():
    backend, c, client, sid = setup()
    before, _ = balance(backend)
    FakeCoverLetterRenderer.raise_on_render = RuntimeError("no fonts")
    order(client, sid)

    client.drain()

    assert balance(backend) == (before, 0)
    assert c.sessions.get(USER_A, sid).cover_letter_text is None


def test_double_click_makes_one_job():
    backend, c, client, sid = setup()
    before, _ = balance(backend)

    first, again = order(client, sid), order(client, sid)
    other = order(client, sid, key="order-key-2")

    assert again.json() == first.json()
    assert other.status_code == 409 and other.json()["code"] == "LETTER_IN_PROGRESS"
    assert balance(backend) == (before, PRICE)
    assert len([j for j in c.jobs.rows.values() if j.kind == "cover_letter"]) == 1


def test_an_existing_letter_is_not_bought_again():
    _, _, client, sid = setup(cover_letter_text="Dear team")
    reply = order(client, sid)
    assert reply.status_code == 409 and reply.json()["code"] == "LETTER_EXISTS"


def test_a_session_from_before_evidence_cannot_order_one():
    _, _, client, sid = setup(evidence=None)
    reply = order(client, sid)
    assert reply.status_code == 409 and reply.json()["code"] == "LETTER_UNAVAILABLE"


def test_a_stale_price_is_refused():
    backend, c, client, sid = setup()
    reply = order(client, sid, body={**BODY, "quoted_price": 4})
    assert reply.status_code == 409 and reply.json()["code"] == "PRICE_CHANGED"
    assert balance(backend)[1] == 0


def test_the_key_is_required_and_another_user_sees_nothing():
    _, _, client, sid = setup()
    url = f"/sessions/{sid}/cover-letter/generate"
    assert client.post(url, json=BODY, headers=auth_header()).status_code == 400
    assert order(client, sid, token=TOKEN_B).status_code == 404


def test_insufficient_credits_writes_nothing():
    backend, c, client, sid = setup()
    backend.credits.balances[USER_A] = (PRICE - 1, 0)

    reply = order(client, sid)

    assert reply.status_code == 402
    assert not c.jobs.rows and balance(backend) == (PRICE - 1, 0)


def test_letter_uses_the_edited_cv():
    backend, c, client, sid = setup()
    cv = dict(c.sessions.get(USER_A, sid).tailored_cv)
    cv["work_experience"] = [dict(job) for job in cv["work_experience"]]
    cv["work_experience"][0]["responsibilities"] = ["Edited by hand before the letter"]
    c.sessions.update(USER_A, sid, tailored_cv=cv)

    order(client, sid)
    client.drain()

    sent = "".join(m.content for r in backend.gateway.requests for m in r.messages)
    assert "Edited by hand before the letter" in sent


def test_killed_worker_retries_the_letter_not_the_cv():
    backend, c, client, sid = setup()
    before, _ = balance(backend)
    job_id = order(client, sid).json()["job_id"]
    seq = c.jobs.get_any(job_id).enqueue_seq
    c.jobs.claim(job_id, seq, c.job_clock.now())  # a worker takes it and dies
    backend.clock.advance(600)

    asyncio.run(stale({"c": c}))
    client.drain()

    assert c.jobs.get_any(job_id).status == "succeeded"
    assert balance(backend) == (before - PRICE, 0)


def test_reaper_settles_letter_reservation_only():
    backend, c, client, sid = setup()
    generation = c.credit_ops.reserve(USER_A, sid, 8, "old-generation-hold")
    job_id = order(client, sid).json()["job_id"]
    now = c.job_clock.now()
    c.jobs.transition(job_id, "abandon", now, error_code="X")  # ended, never settled
    backend.clock.advance(600)

    asyncio.run(orphans({"c": c}))

    job = c.jobs.get_any(job_id)
    assert c.credit_ops.reservation(USER_A, job.reservation_id).status == "released"
    assert c.credit_ops.reservation(USER_A, generation).status == "held"


def test_the_generate_runner_never_takes_a_letter_job():
    _, c, client, sid = setup()
    job_id = order(client, sid).json()["job_id"]
    seq = c.jobs.get_any(job_id).enqueue_seq
    asyncio.run(LetterRunner(c).run(job_id, seq + 5))  # a stale delivery
    assert c.jobs.get_any(job_id).status == "queued"


def _job_done_but_not_handed_over(backend, c, client, sid) -> str:
    """The job is marked succeeded a moment before its letter is saved and its hold settled."""
    job_id = order(client, sid).json()["job_id"]
    c.jobs.rows[job_id] = replace(c.jobs.rows[job_id], status="succeeded")
    return job_id


def test_no_second_letter_is_sold_while_the_first_is_being_handed_over():
    backend, c, client, sid = setup()
    before, _ = balance(backend)
    _job_done_but_not_handed_over(backend, c, client, sid)

    again = order(client, sid, key="order-key-2")

    assert again.status_code == 409 and again.json()["code"] == "LETTER_IN_PROGRESS"
    assert balance(backend) == (before, PRICE)
    assert status(client, sid)["letter_job"]["status"] == "running"


def test_a_letter_that_could_not_be_handed_over_shows_as_failed_with_its_refund():
    backend, c, client, sid = setup()
    job_id = _job_done_but_not_handed_over(backend, c, client, sid)
    held = c.jobs.rows[job_id].reservation_id
    c.credit_ops.settle(held, 0, f"settle:{held}")

    shown = status(client, sid)["letter_job"]

    assert shown["status"] == "failed"
    assert shown["refund"] == {"captured": 0, "released": PRICE}
