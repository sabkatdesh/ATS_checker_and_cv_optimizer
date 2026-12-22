"""Workers killed, stops ignored, Redis lost: no job is lost and each is settled exactly once."""

import time

from tests.live._client import Listener
from tests.live._procs import FAST, Proc, latency, until
from tests.live._redis_server import redis_stopped, restart_and_flush

PRICE = 8
HALF = PRICE // 2  # kept of a run stopped while rewriting
REAP_S = 100  # stale after 10 s, then the next minute's tick, then the hand-over
DEAF = {"QUEUE__CANCEL_WATCH_S": "3600"}  # the run never notices a stop by itself


def _holder(workers: list[Proc], db, job_id: str) -> Proc:
    """The worker running the job now: Arq logs each delivery it takes."""
    delivery = f"{job_id}:{db.job(job_id)['enqueue_seq']}"
    held = [w for w in workers if w.alive and delivery in w.text()]
    assert len(held) == 1, f"{len(held)} workers took the delivery"
    return held[0]


def _second_attempt(db, job_id: str) -> bool:
    row = db.job(job_id)
    return row["status"] == "running" and row["attempt"] == 2


def test_kill_worker_resumes(stack, user_a, db) -> None:
    stack.api()
    workers = [stack.worker(**FAST, **latency(rewrite=12)) for _ in range(2)]
    session_id, job_id = user_a.start_rewriting()
    _holder(workers, db, job_id).kill()
    until(lambda: _second_attempt(db, job_id), REAP_S, "the other worker to take over")
    assert _holder(workers, db, job_id).alive
    user_a.wait(job_id, "succeeded")
    types = [e["type"] for e in db.events(job_id)]
    assert "warning" in types and types.count("done") == 1
    # It went on from the checkpoint: the question was asked once.
    assert types.count("question") == 1
    assert db.settlement(user_a.id, session_id) == {"capture": PRICE}


def test_two_killed_workers_fail_the_job_and_refund_it(stack, user_a, db) -> None:
    stack.api()
    slow = {**FAST, **latency(rewrite=60)}
    workers = [stack.worker(**slow) for _ in range(2)]
    session_id, job_id = user_a.start_rewriting()
    _holder(workers, db, job_id).kill()
    until(lambda: _second_attempt(db, job_id), REAP_S, "the other worker to take over")
    _holder(workers, db, job_id).kill()
    stack.worker(**slow)
    failed = user_a.wait(job_id, "failed", timeout_s=REAP_S)
    assert failed["error_code"] == "WORKER_LOST"
    assert db.settlement(user_a.id, session_id) == {"release": PRICE}
    assert db.session(session_id)["status"] == "failed"


def test_hard_abort_within_32s(stack, user_a, db, record_property) -> None:
    stack.api()
    stack.worker(**FAST, **DEAF, **latency(rewrite=140))
    session_id, job_id = user_a.start_rewriting()
    assert user_a.cancel(job_id).status_code == 202
    time.sleep(5)
    assert user_a.job(job_id)["status"] == "cancelling"  # nobody listened
    user_a.wait(job_id, "cancelled", timeout_s=45)
    row = db.job(job_id)
    took = (row["finished_at"] - row["cancel_requested_at"]).total_seconds()
    record_property("hard_abort_s", took)
    print(f"hard abort took {took:.2f} s")  # noqa: T201
    assert 29 <= took <= 32
    assert db.session(session_id)["status"] == "cancelled"
    assert db.settlement(user_a.id, session_id) == {"capture": HALF, "release": HALF}


def test_cancel_within_2s(stack, user_a, db, record_property) -> None:
    stack.api()
    stack.worker(**FAST, **latency(rewrite=140))
    session_id, job_id = user_a.start_rewriting()
    page = Listener(user_a, job_id)
    until(lambda: "progress" in page.types(), 15, "the page to be connected")
    pressed = time.monotonic()
    r = user_a.cancel(job_id)
    assert (r.status_code, r.json()["status"]) == (202, "cancelling")
    page.join(20)
    seen = page.frames[-1].at - pressed
    row = db.job(job_id)
    took = (row["finished_at"] - row["cancel_requested_at"]).total_seconds()
    record_property("cancel_s", took)
    print(f"cancel took {took:.2f} s; its event came {seen:.2f} s after the click")  # noqa: T201
    assert took < 2
    last = page.frames[-1]
    assert last.type == "cancelled"
    assert last.data["refund"] == {"captured": HALF, "released": PRICE - HALF}
    assert db.settlement(user_a.id, session_id) == {"capture": HALF, "release": HALF}


def test_a_dead_workers_stop_is_enforced(stack, user_a, db) -> None:
    """The worker dies, then the user presses Stop: enforce_cancel on the other worker finds the
    heartbeat stale and ends the job, without waiting for the reaper's forced stop."""
    stack.api(QUEUE__CANCEL_GRACE_S="12")
    workers = [stack.worker(**FAST, **latency(rewrite=60)) for _ in range(2)]
    session_id, job_id = user_a.start_rewriting()
    _holder(workers, db, job_id).kill()
    assert user_a.cancel(job_id).status_code == 202
    user_a.wait(job_id, "cancelled", timeout_s=REAP_S)
    assert db.settlement(user_a.id, session_id) == {"capture": HALF, "release": HALF}


def test_redis_restart_mid_job(stack, user_a, user_b, db) -> None:
    """One job is mid-rewrite and one still queued when Redis restarts and comes back empty."""
    stack.api()
    worker = stack.worker(**{**FAST, "QUEUE__MAX_JOBS": "1"}, **latency(rewrite=20))
    session_a, job_a = user_a.start_rewriting()
    page = Listener(user_a, job_a)
    session_b, job_b = user_b.start()
    until(lambda: "progress" in page.types(), 15, "the page to be connected")
    restart_and_flush()
    user_a.wait(job_a, "succeeded")
    page.join(30)
    seqs = [f.seq for f in page.frames if f.type != "ping"]
    assert page.types()[-1] == "done"
    assert seqs == [e["seq"] for e in db.events(job_a)], "the open page missed or repeated events"

    user_b.wait(job_b, "awaiting_input", timeout_s=200)  # its delivery was lost with Redis
    assert db.job(job_b)["enqueue_seq"] > 1
    assert user_b.reply(session_b).status_code == 200
    user_b.wait(job_b, "succeeded")
    assert worker.alive
    assert db.settlement(user_a.id, session_a) == {"capture": PRICE}
    assert db.settlement(user_b.id, session_b) == {"capture": PRICE}


def test_redis_stopped(stack, user_a, user_b, db) -> None:
    """With Redis down a stop still lands (through Postgres), a reply and a start are refused
    with nothing changed, and all of it works again once Redis is back."""
    api = stack.api()
    stack.worker(**FAST, **latency(rewrite=100))
    session_b, job_b = user_b.start()
    user_b.wait(job_b, "awaiting_input")
    session_a, job_a = user_a.start_rewriting()
    with redis_stopped():
        assert user_a.cancel(job_a).status_code == 202
        user_a.wait(job_a, "cancelled", timeout_s=20)

        refused = user_b.reply(session_b)
        assert (refused.status_code, refused.json()["code"]) == (503, "QUEUE_UNAVAILABLE")
        assert db.job(job_b)["status"] == "awaiting_input" and db.job(job_b)["input"] is None
        assert db.session(session_b)["status"] == "awaiting_input"

        rows = [db.count(t, user_a.id) for t in ("cv_sessions", "jobs", "idempotency_keys")]
        refused = user_a.try_start()
        assert (refused.status_code, refused.json()["code"]) == (503, "QUEUE_UNAVAILABLE")
        after = [db.count(t, user_a.id) for t in ("cv_sessions", "jobs", "idempotency_keys")]
        assert after == rows
    warned = [e for e in api.events() if e.get("event") == "ratelimit.unavailable"]
    assert len(warned) == 1  # one line a minute, and every request passed
    until(lambda: user_b.reply(session_b).status_code == 200, 30, "the reply to be accepted")
    user_b.wait_rewriting(job_b, timeout_s=120)
    assert user_b.cancel(job_b).status_code == 202
    user_b.wait(job_b, "cancelled", timeout_s=20)
    for user, session_id in ((user_a, session_a), (user_b, session_b)):
        assert db.session(session_id)["status"] == "cancelled"
        assert db.settlement(user.id, session_id) == {"capture": HALF, "release": HALF}
