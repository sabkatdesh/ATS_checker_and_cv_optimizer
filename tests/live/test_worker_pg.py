"""One API and real workers on real Postgres: whole runs, from the request to the stored PDF."""

import uuid

from tests.integration.jobs.privacy_world import CV_TEXT
from tests.live._client import Listener
from tests.live._procs import FAST, latency, until

PRICE = 8


def test_generate_runs_to_a_stored_pdf(stack, user_a, db) -> None:
    stack.api()
    stack.worker(**FAST)
    session_id, job_id = user_a.start()
    paused = user_a.wait(job_id, "awaiting_input")
    assert paused["refund_progress"] == "analysed"
    assert user_a.reply(session_id).status_code == 200
    done = user_a.wait(job_id, "succeeded")
    assert done["pct"] == 100

    session = db.session(session_id)
    assert session["status"] == "succeeded" and session["current_render_id"] is not None
    listed = {s["thread_id"]: s for s in user_a.http.get("/sessions").json()["sessions"]}
    pdf = user_a.http.get(listed[session_id]["pdf_url"], headers={"Authorization": ""})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")  # WeasyPrint, in the pool
    assert db.settlement(user_a.id, session_id) == {"capture": PRICE}
    row = db.job(job_id)
    assert (row["input"], row["attempt"], row["status"]) == (None, 1, "succeeded")
    left = db.admin.execute(
        "select count(*) as n from lg.checkpoints where thread_id = %s", (session_id,)
    )
    assert left.fetchone()["n"] == 0


def test_close_browser_job_completes(stack, user_a, db) -> None:
    """Nobody listens and nobody polls while it runs; the result is there on the next visit."""
    stack.api()
    stack.worker(**FAST, **latency(rewrite=3))
    session_id, job_id = user_a.start()
    asked = lambda: any(e["type"] == "question" for e in db.events(job_id))  # noqa: E731
    until(asked, 60, "the question")
    assert user_a.reply(session_id).status_code == 200
    until(lambda: db.events(job_id)[-1]["type"] == "done", 90, "the job to finish alone")
    listed = {s["thread_id"]: s for s in user_a.http.get("/sessions").json()["sessions"]}
    assert listed[session_id]["status"] == "complete" and listed[session_id]["pdf_url"]


def test_import_job_result_is_read_once(stack, user_a, db) -> None:
    stack.api()
    stack.worker(**FAST, **latency(profile_import=3))
    r = user_a.post("/profile/import-cv", {"cv_text": CV_TEXT}, key=str(uuid.uuid4()))
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    path = f"/profile/import/{job_id}/result"
    early = user_a.http.get(path)
    assert early.status_code == 202 and early.json()["status"] in ("queued", "running")
    page = Listener(user_a, job_id)
    page.join(60)
    assert page.types()[-1] == "done"
    row = db.job(job_id)
    assert row["session_id"] is None and row["input"] is None and row["result"] is not None
    first = user_a.http.get(path)
    assert first.status_code == 200
    assert first.json()["profile"]["meta"]["full_name"] == "Jane Example"
    again = user_a.http.get(path)
    assert (again.status_code, again.json()["code"]) == (410, "IMPORT_RESULT_GONE")
    assert db.job(job_id)["result"] is None


def test_heartbeat_moves_while_a_job_runs(stack, user_a, db) -> None:
    stack.api()
    stack.worker(**{**FAST, "QUEUE__HEARTBEAT_S": "1"}, **latency(jd_extract=8))
    _, job_id = user_a.start()
    user_a.wait(job_id, "running")
    beats = {db.job(job_id)["heartbeat_at"]}

    def moved() -> bool:
        beats.add(db.job(job_id)["heartbeat_at"])
        return len(beats) >= 3

    until(moved, 10, "three different heartbeats")


def test_reaper_and_stop_run_with_every_slot_busy(stack, user_a, user_b, db) -> None:
    """Both run slots of the only worker hold a hanging job: the reaper still ticks, and a stop
    the worker does not listen to is still enforced."""
    stack.api(QUEUE__CANCEL_GRACE_S="2")
    deaf = {"QUEUE__CANCEL_WATCH_S": "3600"}
    worker = stack.worker(**FAST, **deaf, **latency(every=300))
    jobs = [user.start()[1] for user in (user_a, user_b)]
    for user, job_id in zip((user_a, user_b), jobs, strict=True):
        user.wait(job_id, "running")
    until(lambda: "cron:reap" in worker.text(), 75, "a reaper tick")
    assert user_a.cancel(jobs[0]).status_code == 202
    user_a.wait(jobs[0], "cancelled", timeout_s=15)
    assert user_b.job(jobs[1])["status"] == "running"
