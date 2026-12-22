"""Load smoke of the job runtime: many generations at once on the real API and two real workers.

    M6_LIVE=1 M4_PROJECT_REF=<dev project> \\
        uv run python scripts/load_smoke_jobs.py --jobs 50 --llm-latency 20

Starts the API (port 8010) and the workers itself, on the dev database and the local Redis, with
the fake LLM taking `--llm-latency` seconds per call: no paid calls. Starts the jobs as the two
live test users, answers each job's question, waits until every job has ended, then checks:

- p95 of the 202 replies to POST /sessions/start (target: under 300 ms);
- every job reached a terminal state;
- no invariant is broken: each job settled once and agrees with its session, one last event per
  job, and the ledger agrees with the balances.

What it created is deleted. Exit code: 0 all targets met, 1 one was missed, 2 it could not run.
Uses the live suite's harness (tests/live), so its gate and its environment variables too.
"""

from __future__ import annotations

import argparse
import logging
import os
import statistics
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import dotenv_values  # noqa: E402

from app.domain.jobs.status import TERMINAL  # noqa: E402
from tests.live._client import LiveUser  # noqa: E402
from tests.live._db import LiveDb  # noqa: E402
from tests.live._procs import Stack, latency  # noqa: E402
from tests.live._session import live_session  # noqa: E402

TARGET_P95_MS = 300
FROM_ENV_FILE = (
    "DB__DSN",
    "M6_ADMIN_DSN",
    "M6_LIVE_USER_A",
    "M6_LIVE_USER_B",
    "SUPABASE_URL",
    "SUPABASE_SECRET_KEY",
    "SUPABASE_PUBLISHABLE_KEY",
)
JOBS_SQL = (
    "select id::text as id, session_id::text as session_id, user_id::text as user_id, status, "
    "error_code from public.jobs where id = any(%s::uuid[])"
)
Started = tuple[LiveUser, str, str, float]  # user, session id, job id, reply time in ms


def p95(values: Sequence[float]) -> float:
    return sorted(values)[max(0, -(-len(values) * 95 // 100) - 1)]


def start_all(users: list[LiveUser], jobs: int, parallel: int) -> list[Started]:
    def one(i: int) -> Started:
        user = users[i % len(users)]
        began = time.perf_counter()
        session_id, job_id = user.start()
        return user, session_id, job_id, (time.perf_counter() - began) * 1000

    with ThreadPoolExecutor(max_workers=parallel) as pool:
        return list(pool.map(one, range(jobs)))


def drive(db: LiveDb, started: list[Started], timeout_s: float) -> dict[str, dict[str, str]]:
    """Answer every question and wait for every job to end; the last rows read, by job."""
    by_id = {job_id: (user, session_id) for user, session_id, job_id, _ in started}
    answered: set[str] = set()
    deadline = time.monotonic() + timeout_s
    said = 0.0
    while True:
        rows = {r["id"]: dict(r) for r in db.admin.execute(JOBS_SQL, (list(by_id),)).fetchall()}
        for job_id, row in rows.items():
            if row["status"] == "awaiting_input" and job_id not in answered:
                user, session_id = by_id[job_id]
                if user.reply(session_id).status_code == 200:
                    answered.add(job_id)
        if all(r["status"] in TERMINAL for r in rows.values()) or time.monotonic() > deadline:
            return rows
        if time.monotonic() - said >= 60:
            said = time.monotonic()
            print("  ", dict(Counter(r["status"] for r in rows.values())), flush=True)
        time.sleep(2)


def violations(db: LiveDb, started: list[Started], rows: dict[str, dict[str, str]]) -> list[str]:
    found = []
    for user, session_id, job_id, _ in started:
        status = rows[job_id]["status"]
        try:
            db.settlement(user.id, session_id)
        except AssertionError as exc:
            found.append(f"{job_id}: settlement: {exc}")
        if db.session(session_id)["status"] != status:
            found.append(f"{job_id}: the session does not agree with the job")
        ends = [e for e in db.events(job_id) if e["type"] in ("done", "error", "cancelled")]
        if len(ends) != 1:
            found.append(f"{job_id}: {len(ends)} last events")
    drift, stuck = db.ledger_problems()
    return (
        found
        + [f"{drift} drifting balances"] * bool(drift)
        + [f"{stuck} stuck holds"] * bool(stuck)
    )


def smoke(args: argparse.Namespace) -> int:
    with live_session() as s, tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as out:
        stack = Stack(s.live, Path(out))
        users: list[LiveUser] = []
        try:
            for user_id in s.live.users:
                s.db.fund(user_id, 10 * args.jobs)
                users.append(LiveUser(user_id, s.token(user_id)))
            stack.api(LIMITS__CONCURRENCY_NEVER_PAID="100000")
            for _ in range(args.workers):
                stack.worker(QUEUE__MAX_JOBS=str(args.max_jobs), **latency(every=args.llm_latency))
            return report(args, s.db, users)
        finally:
            for user in users:
                user.close()
            stack.close()


def report(args: argparse.Namespace, db: LiveDb, users: list[LiveUser]) -> int:
    trip = db.round_trip_ms()
    began = time.monotonic()
    started = start_all(users, args.jobs, args.parallel)
    times = [ms for *_, ms in started]
    print(
        f"started {len(started)} jobs, {args.parallel} at a time: 202 after p50 "
        f"{statistics.median(times):.0f} ms, p95 {p95(times):.0f} ms, max {max(times):.0f} ms "
        f"(one database round trip from here: {trip:.0f} ms)",
        flush=True,
    )
    rows = drive(db, started, args.timeout)
    time.sleep(5)  # the last job's session, settlement and event follow its status
    ended = [r for r in rows.values() if r["status"] in TERMINAL]
    broken = violations(db, started, rows)
    print(f"terminal: {len(ended)}/{args.jobs} in {time.monotonic() - began:.0f} s")
    print("statuses:", dict(Counter((r["status"], r["error_code"]) for r in rows.values())))
    print(f"invariant violations: {len(broken)}")
    for line in broken[:20]:
        print("  ", line)
    fast = p95(times) < TARGET_P95_MS
    print(f"p95 under {TARGET_P95_MS} ms: {'yes' if fast else 'NO'}")
    return 0 if fast and not broken and len(ended) == args.jobs else 1


def load_env() -> bool:
    """The live suite's variables from .env, where not already set. False when it is not enabled."""
    if os.environ.get("M6_LIVE") != "1" or not os.environ.get("M4_PROJECT_REF"):
        print("needs M6_LIVE=1 and M4_PROJECT_REF (the dev project)", file=sys.stderr)
        return False
    values = dotenv_values(ROOT / ".env")
    for name in FROM_ENV_FILE:
        if not os.environ.get(name) and values.get(name):
            os.environ[name] = str(values[name])
    return True


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--jobs", type=int, default=50)
    parser.add_argument("--llm-latency", type=float, default=20, help="seconds per fake LLM call")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--max-jobs", type=int, default=4, help="runs at once in each worker")
    parser.add_argument("--parallel", type=int, default=3, help="start requests at once")
    parser.add_argument("--timeout", type=float, default=2400, help="seconds for all to end")
    args = parser.parse_args(argv)
    if not load_env():
        return 2
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its lines would carry signed URLs
    return smoke(args)


if __name__ == "__main__":
    raise SystemExit(main())
