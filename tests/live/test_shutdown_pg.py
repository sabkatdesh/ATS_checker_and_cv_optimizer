"""A worker going away in good order hands its run to the next one, without using an attempt.

Windows has no SIGTERM for Arq to handle. The closest real tests: `graceful_shutdown` called on a
live run against real Postgres and Redis, and a real worker process in which the handler Arq
registers for SIGTERM is called on its loop, as Linux would. Only the system's delivery of the
signal is left out. (Ctrl+C on Windows is no substitute: it skips that handler, and Arq then
waits for the running jobs to end, however long they take.)"""

import asyncio

from app.workers.run_gate import RunGate
from app.workers.shutdown import graceful_shutdown
from app.workers.tasks.generate import generate
from tests.live._inproc import current, run, start
from tests.live._procs import FAST, latency, until

# The worker's own main; a file appearing stands for the SIGTERM.
TERMINABLE = """
import pathlib, runpy, signal, sys, threading, time
from arq.worker import Worker

handlers = {}
Worker._add_signal_handler = lambda self, signum, handler: handlers.update(
    {signum: (self.loop, handler)}
)

def wait_for_stop():
    while not pathlib.Path(sys.argv[1]).exists():
        time.sleep(0.2)
    loop, handler = handlers[signal.SIGTERM]
    loop.call_soon_threadsafe(handler, signal.SIGTERM)

threading.Thread(target=wait_for_stop, daemon=True).start()
runpy.run_module("app.workers.worker", run_name="__main__")
"""


def test_graceful_shutdown_hands_the_run_over(container, live, db) -> None:
    slow, fast = container({"eligibility": 60}), container()

    async def story() -> None:
        job = await start(slow, live.user_a)
        ctx = {"c": slow, "gate": RunGate(2)}
        running = asyncio.create_task(generate(ctx, job.id, job.enqueue_seq))
        while current(slow, job.id).stage != "analysis":
            await asyncio.sleep(0.2)
        assert await graceful_shutdown(ctx, grace_s=0.5) == 1
        await asyncio.gather(running, return_exceptions=True)

        row = current(slow, job.id)
        assert (row.status, row.attempt, row.enqueue_seq) == ("queued", 0, job.enqueue_seq + 1)
        assert await slow.queue.exists(f"{job.id}:{row.enqueue_seq}")
        assert await graceful_shutdown(ctx, grace_s=0.5) == 0  # nothing left to hand over

        await generate({"c": fast, "gate": RunGate(2)}, job.id, row.enqueue_seq)
        row = current(fast, job.id)
        assert (row.status, row.attempt) == ("awaiting_input", 1)
        await fast.aclose_job_clients()

    run(slow, story())
    assert db.fund(live.user_a, 0)[1] == 8  # still the one hold


def test_a_terminated_worker_process_hands_its_run_over(stack, user_a, db, tmp_path) -> None:
    stack.api()
    going = stack._start(  # noqa: SLF001 - a worker with another entry line
        "going",
        ["-c", TERMINABLE, str(tmp_path / "stop")],
        {**FAST, **latency(rewrite=60), "DB__POOL_MAX": "2", "QUEUE__SHUTDOWN_GRACE_S": "2"},
    )
    going.wait_event("worker.started")
    session_id, job_id = user_a.start_rewriting()
    seq = db.job(job_id)["enqueue_seq"]
    (tmp_path / "stop").touch()
    until(lambda: not going.alive, 40, "the worker to exit")
    row = db.job(job_id)
    assert (row["status"], row["attempt"], row["enqueue_seq"]) == ("queued", 0, seq + 1)
    assert going.saw("worker.drained", requeued=1) and going.saw("worker.stopped")
    assert going.popen.returncode == 0

    stack.worker(**FAST)
    user_a.wait(job_id, "succeeded")
    assert db.job(job_id)["attempt"] == 1
    assert db.settlement(user_a.id, session_id) == {"capture": 8}
