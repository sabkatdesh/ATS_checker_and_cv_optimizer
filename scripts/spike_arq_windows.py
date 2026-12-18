# /// script
# requires-python = ">=3.12"
# dependencies = ["arq==0.28.0", "redis==5.3.1"]
# ///
"""M6 spike: does Arq behave on this Windows machine the way the M6 design assumes?

Needs a Redis 7 (the WSL one on :6380). Point M6_REDIS_URL at a scratch db, e.g.
redis://127.0.0.1:6380/15. Everything runs on a throwaway Arq queue name and is cleaned up.

Checks:
  (a) an Arq Worker runs on a selector event loop
  (b) Job.abort() with allow_abort_jobs=True raises CancelledError in a sleeping task
      within poll_delay + 1s
  (c) enqueueing an explicit _job_id that is already queued returns None
  (d) what Ctrl+Break and taskkill do to the worker (does on_shutdown run?)
  (e) Redis commands per idle minute at poll_delay=0.5 (INFO commandstats)

Run:  uv run scripts/spike_arq_windows.py [--idle-s 60]
"""

# ruff: noqa: S603, S607
import argparse
import asyncio
import os
import signal
import subprocess
import sys
import time
import uuid

POLL_DELAY_S = 0.5
QUEUE = os.environ.setdefault("SPIKE_QUEUE", f"spike:{uuid.uuid4().hex[:8]}")  # child inherits
KEY = f"{QUEUE}:"  # all marker keys start with the queue name


def _redis_url() -> str:
    url = os.environ.get("M6_REDIS_URL", "").strip()
    if not url:
        sys.exit(
            "M6_REDIS_URL is not set. Start Redis 7 (WSL, port 6380) and set it, e.g. "
            "M6_REDIS_URL=redis://127.0.0.1:6380/15"
        )
    return url


def _selector_policy() -> None:
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


# ---- worker side -------------------------------------------------------------------------


async def sleeper(ctx: dict) -> None:
    await ctx["redis"].set(KEY + "started", "1")
    try:
        await asyncio.sleep(60)
    except asyncio.CancelledError:
        await ctx["redis"].set(KEY + "cancelled", str(time.monotonic()))
        raise


async def _on_startup(ctx: dict) -> None:
    await ctx["redis"].set(KEY + "up", "1")


async def _on_shutdown(ctx: dict) -> None:
    await ctx["redis"].set(KEY + "shutdown_ran", "1")


def _worker_kwargs(url: str, handle_signals: bool) -> dict:
    from arq.connections import RedisSettings

    return dict(
        functions=[sleeper],
        redis_settings=RedisSettings.from_dsn(url),
        queue_name=QUEUE,
        poll_delay=POLL_DELAY_S,
        allow_abort_jobs=True,
        handle_signals=handle_signals,
        on_startup=_on_startup,
        on_shutdown=_on_shutdown,
    )


def _run_worker_process(url: str, handle_signals: bool) -> None:
    """Child entry point: a real Arq worker in its own process, like production."""
    from arq.worker import Worker

    _selector_policy()
    worker = Worker(**_worker_kwargs(url, handle_signals))
    try:
        worker.run()
    except BaseException as exc:  # noqa: BLE001 - the spike reports whatever happened
        print(f"worker exited: {type(exc).__name__}", flush=True)
        raise


# ---- checks ------------------------------------------------------------------------------


async def check_in_process(url: str) -> dict:
    from arq import create_pool
    from arq.connections import RedisSettings
    from arq.worker import Worker

    out: dict = {}
    loop = asyncio.get_running_loop()
    out["a_loop_class"] = type(loop).__name__
    out["a_selector_loop"] = isinstance(loop, asyncio.SelectorEventLoop)

    pool = await create_pool(RedisSettings.from_dsn(url), default_queue_name=QUEUE)
    worker = Worker(**_worker_kwargs(url, handle_signals=False))
    task = asyncio.create_task(worker.async_run())
    try:
        job = await pool.enqueue_job("sleeper", _job_id="spike-abort")
        deadline = time.monotonic() + 10
        while not await pool.get(KEY + "started"):
            if time.monotonic() > deadline:
                out["b_error"] = "task never started"
                return out
            await asyncio.sleep(0.1)
        t0 = time.monotonic()
        try:
            await job.abort(timeout=5, poll_delay=0.1)
        except Exception as exc:  # noqa: BLE001
            out["b_abort_raised"] = type(exc).__name__
        await asyncio.sleep(0.2)
        raw = await pool.get(KEY + "cancelled")
        out["b_cancelled_error_seen"] = raw is not None
        if raw is not None:
            out["b_seconds_to_cancel"] = round(float(raw) - t0, 2)
            out["b_within_poll_delay_plus_1s"] = float(raw) - t0 <= POLL_DELAY_S + 1.0

        first = await pool.enqueue_job("sleeper", _job_id="spike-dedupe", _defer_by=3600)
        second = await pool.enqueue_job("sleeper", _job_id="spike-dedupe", _defer_by=3600)
        out["c_first_enqueue_is_job"] = first is not None
        out["c_second_enqueue_is_none"] = second is None
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        try:
            await worker.close()
        except Exception as exc:  # noqa: BLE001 - arq's close() uses signal.SIGUSR1 (absent on Windows)
            out["worker_close_error"] = f"{type(exc).__name__}: {exc}"
        await pool.aclose()
    return out


def _total_calls(info: dict) -> int:
    return sum(v["calls"] for v in info.values())


async def check_idle_and_shutdown(url: str, idle_s: int) -> dict:
    import redis.asyncio as aioredis

    r = aioredis.from_url(url, socket_timeout=5)
    out: dict = {}
    for mode, handle_signals in (("ctrl_break", True), ("taskkill", True)):
        await r.delete(KEY + "up", KEY + "shutdown_ran")
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
        proc = subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), "--worker", str(int(handle_signals))],
            env=os.environ.copy(),
            creationflags=flags,
        )
        try:
            for _ in range(100):
                if await r.get(KEY + "up") or proc.poll() is not None:
                    break
                await asyncio.sleep(0.1)
            out[f"{mode}_worker_started"] = bool(await r.get(KEY + "up"))
            if mode == "ctrl_break" and out[f"{mode}_worker_started"]:
                before = _total_calls(await r.info("commandstats"))
                await asyncio.sleep(idle_s)
                after = _total_calls(await r.info("commandstats"))
                # two INFO calls were ours
                out["e_idle_seconds"] = idle_s
                out["e_commands_in_window"] = after - before - 1
                out["e_commands_per_min"] = round((after - before - 1) * 60 / idle_s, 1)
            if proc.poll() is None:
                if mode == "ctrl_break":
                    sig = signal.CTRL_BREAK_EVENT if sys.platform == "win32" else signal.SIGINT
                    proc.send_signal(sig)
                else:
                    subprocess.run(
                        ["taskkill", "/F", "/PID", str(proc.pid)], capture_output=True, check=False
                    )
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    out[f"{mode}_needed_hard_kill_after_15s"] = True
            out[f"{mode}_exit_code"] = proc.returncode
            out[f"{mode}_on_shutdown_ran"] = bool(await r.get(KEY + "shutdown_ran"))
        finally:
            if proc.poll() is None:
                proc.kill()
    await r.aclose()
    return out


async def _cleanup(url: str) -> None:
    import redis.asyncio as aioredis

    r = aioredis.from_url(url, socket_timeout=5)
    keys = [k async for k in r.scan_iter(match=f"{QUEUE}*")]
    keys += [k async for k in r.scan_iter(match="arq:*spike-*")]
    if keys:
        await r.delete(*keys)
    await r.aclose()


async def _main(idle_s: int) -> int:
    url = _redis_url()
    results: dict = {"python": sys.version.split()[0], "platform": sys.platform, "queue": QUEUE}
    try:
        results.update(await check_in_process(url))
        results.update(await check_idle_and_shutdown(url, idle_s))
    finally:
        await _cleanup(url)
    for k, v in results.items():
        print(f"{k}: {v}")
    ok = results.get("a_selector_loop") and results.get("b_within_poll_delay_plus_1s")
    print("RESULT:", "a and b pass" if ok else "a or b FAILED: stop and report before Task 4")
    return 0 if ok else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--idle-s", type=int, default=60, help="idle window for check (e)")
    parser.add_argument("--worker", metavar="HANDLE_SIGNALS", help=argparse.SUPPRESS)
    args = parser.parse_args()
    url = _redis_url()
    if args.worker is not None:
        _run_worker_process(url, bool(int(args.worker)))
        return
    _selector_policy()
    sys.exit(asyncio.run(_main(args.idle_s)))


if __name__ == "__main__":
    main()
