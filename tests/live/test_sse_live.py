"""The event stream over real sockets from real uvicorn: live, replayed, idle, capped, dropped."""

import time

from app.ports.progress import channel
from tests.live._client import Listener
from tests.live._procs import FAST, latency, until

STEP_S = 2  # the fake LLM's time per call


def _seqs(frames) -> list[int]:
    return [f.seq for f in frames if f.type != "ping"]


def test_sse_replay_live(stack, user_a, db, redis_app) -> None:
    """The page reads, loses its connection, misses events and comes back with Last-Event-ID."""
    stack.api()
    stack.worker(**FAST, **latency(every=STEP_S))
    session_id, job_id = user_a.start()
    first = []
    stream = user_a.frames(job_id)
    for frame in stream:
        first.append(frame)
        if len(_seqs(first)) == 3:
            break
    stream.close()  # the socket goes away mid-stream
    name = channel(job_id)
    until(lambda: dict(redis_app.pubsub_numsub(name))[name.encode()] == 0, 10, "the unsubscribe")

    user_a.wait(job_id, "awaiting_input")
    missed = [e["seq"] for e in db.events(job_id)]
    assert missed[-1] > first[-1].seq + 1

    second = []
    replied = 0.0
    for frame in user_a.frames(job_id, last_id=first[-1].seq):
        second.append(frame)
        if frame.type == "question":
            replied = time.monotonic()
            assert user_a.reply(session_id).status_code == 200
    stored = db.events(job_id)
    assert _seqs(first) + _seqs(second) == [e["seq"] for e in stored]
    assert [f.type for f in first + second if f.type != "ping"] == [e["type"] for e in stored]
    assert second[-1].type == "done"

    # Not buffered: the frames after the reply came one by one as each step ran.
    live = [f.at for f in second if f.at > replied]
    gaps = [b - a for a, b in zip(live, live[1:], strict=False)]
    assert sum(g >= STEP_S * 0.7 for g in gaps) >= 2, [round(g, 2) for g in gaps]

    # After the end, a late reader still gets all of it and the stream closes by itself.
    page = Listener(user_a, job_id)
    page.join(20)
    assert _seqs(page.frames) == [e["seq"] for e in stored]


def test_an_idle_stream_is_kept_open_with_pings(stack, user_a, db) -> None:
    stack.api(QUEUE__SSE_PING_S="2")
    stack.worker(**FAST, **latency(jd_extract=10))
    _, job_id = user_a.start()
    page = Listener(user_a, job_id)
    user_a.wait(job_id, "awaiting_input")
    assert page.types().count("ping") >= 3
    assert user_a.cancel(job_id).status_code == 200  # a paused job is stopped at once
    page.join(20)
    assert page.types()[-1] == "cancelled"


def test_a_capped_stream_goes_on_after_a_reconnect(stack, user_a, db) -> None:
    stack.api(QUEUE__SSE_CAP_S="4")
    stack.worker(**FAST, **latency(every=STEP_S))
    session_id, job_id = user_a.start()
    seqs: list[int] = []
    connections = 0
    replied = ended = False
    while not ended:
        connections += 1
        assert connections < 60
        opened = time.monotonic()
        for frame in user_a.frames(job_id, last_id=seqs[-1] if seqs else None):
            seqs += _seqs([frame])
            ended = frame.type == "done"
            if frame.type == "question" and not replied:
                replied = True
                assert user_a.reply(session_id).status_code == 200
        assert time.monotonic() - opened < 9
    assert connections >= 3
    assert seqs == [e["seq"] for e in db.events(job_id)]


def test_a_stream_belongs_to_its_user(stack, user_a, user_b, db) -> None:
    api = stack.api()
    _, job_id = user_a.start()
    path = f"/jobs/{job_id}/events"
    other = user_b.http.get(path)
    assert (other.status_code, other.json()["code"]) == (404, "JOB_NOT_FOUND")
    assert user_b.http.get(f"/jobs/{job_id}").status_code == 404
    assert user_b.cancel(job_id).status_code == 404
    assert user_a.http.get(path, headers={"Authorization": ""}).status_code == 401
    preflight = user_a.http.options(
        path,
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization,last-event-id",
        },
    )
    assert preflight.status_code == 200
    allowed = preflight.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed and "last-event-id" in allowed
    assert api.alive
