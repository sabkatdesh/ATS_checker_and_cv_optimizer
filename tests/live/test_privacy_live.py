"""Nothing a person typed leaves the places made for it: with canaries in the CV, the job
description and the answers, real processes keep them out of logs, events, Redis and errors."""

import json

import redis

from tests.integration.jobs.privacy_world import (
    ANSWER_TEXT,
    CV_TEXT,
    JD_TEXT,
    assert_clean,
)
from tests.live._env import REDIS_APP_URL
from tests.live._procs import FAST, latency, until


def _redis_dump() -> str:
    """Every value in the app's Redis db, whatever its type, as text."""
    client = redis.Redis.from_url(REDIS_APP_URL)
    parts: list[bytes] = []
    for key in client.scan_iter("*"):
        parts += [key, client.dump(key) or b""]
        if client.type(key) == b"string":  # DUMP may compress; the value itself does not
            parts.append(client.get(key) or b"")
    client.close()
    return b"\n".join(parts).decode("utf-8", "replace")


def test_no_canary_leaves_its_place(stack, user_a, db) -> None:
    sql = "select id, cv_data from public.master_profiles where user_id = %s and is_default"
    saved = db.admin.execute(sql, (user_a.id,)).fetchone()
    stack.api()
    first = stack.worker(**FAST, **latency(rewrite=8, profile_import=2))
    second = stack.worker(**FAST, **latency(rewrite=8, profile_import=2))
    dumps: list[str] = []
    try:
        assert user_a.post("/profile", {"summary": CV_TEXT}).status_code == 200
        # A whole run whose worker is killed half-way, so errors and repairs are logged too.
        session_id, job_id = user_a.start(jd=JD_TEXT)
        dumps.append(_redis_dump())
        user_a.wait(job_id, "awaiting_input")
        assert user_a.reply(session_id, ANSWER_TEXT).status_code == 200
        dumps.append(_redis_dump())
        user_a.wait_rewriting(job_id)
        delivery = f"{job_id}:{db.job(job_id)['enqueue_seq']}"
        (first if delivery in first.text() else second).kill()
        until(lambda: db.job(job_id)["attempt"] == 2, 100, "the other worker to take over")
        user_a.wait(job_id, "succeeded")

        imported = user_a.post("/profile/import-cv", {"cv_text": CV_TEXT}).json()["job_id"]
        dumps.append(_redis_dump())
        user_a.wait(imported, "succeeded")
        bad = user_a.post("/profile/import-cv", {"cv_text": [CV_TEXT]})
        assert bad.status_code == 422
        assert_clean("the 422", bad.text)
    finally:
        cv_data = json.dumps(saved["cv_data"])
        db.admin.execute(
            "update public.master_profiles set cv_data = %s::jsonb where id = %s",
            (cv_data, saved["id"]),
        )
    for proc in stack.procs:
        assert proc.text(), f"{proc.name} logged nothing"
        assert_clean(f"{proc.name} output", proc.text())
    for dump in dumps:
        assert_clean("redis", dump)
    for job in (job_id, imported):
        assert db.events(job)
        assert_clean("job_events", json.dumps(db.events(job), ensure_ascii=False))
        row = db.job(job)
        assert row["input"] is None
        assert_clean("the job row", str(row))
