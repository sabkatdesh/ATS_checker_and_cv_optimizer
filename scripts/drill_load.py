"""Load drill against staging (fake model): everyone starts at once, and one double-clicks.

    DRILL_USERS=a@x,b@x DRILL_PASSWORD=... DRILL_API_URL=... DRILL_SUPABASE_URL=... \\
        DRILL_PUBLISHABLE_KEY=... python scripts/drill_load.py

The users need a saved profile, accepted terms and credits. Run scripts/check_ledger.py after.
Prints counts and timings only.
"""

from __future__ import annotations

import os
import sys
import time
import uuid
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.smoke_deployed import JOB_POST  # noqa: E402

P95_LIMIT_S = 1.0


@dataclass(frozen=True)
class Report:
    statuses: dict[int, int]
    p95_s: float
    problems: list[str]


def p95(values: Sequence[float]) -> float:
    return sorted(values)[max(0, -(-len(values) * 95 // 100) - 1)]


def drill(
    client: httpx.Client,
    api: str,
    supabase_url: str,
    publishable_key: str,
    emails: list[str],
    password: str,
) -> Report:
    def sign_in(email: str) -> str:
        response = client.post(
            f"{supabase_url}/auth/v1/token?grant_type=password",
            headers={"apikey": publishable_key},
            json={"email": email, "password": password},
        )
        response.raise_for_status()
        return str(response.json()["access_token"])

    def start(token: str, key: str) -> tuple[httpx.Response, float]:
        began = time.perf_counter()
        response = client.post(
            f"{api}/sessions/start",
            headers={"Authorization": f"Bearer {token}", "Idempotency-Key": key},
            json={"job_description": JOB_POST},
        )
        return response, time.perf_counter() - began

    tokens = [sign_in(email) for email in emails]
    keys = [uuid.uuid4().hex for _ in tokens]
    with ThreadPoolExecutor(max_workers=len(tokens)) as pool:
        results = list(pool.map(start, tokens, keys))
    first, _ = results[0]
    again, _ = start(tokens[0], keys[0])

    statuses = Counter(response.status_code for response, _ in results)
    slowest = p95([seconds for _, seconds in results])
    problems = []
    errors = sum(count for code, count in statuses.items() if code >= 500 and code != 503)
    if errors:
        problems.append(f"{errors} starts answered with a server error")
    if first.status_code == 202 and (
        again.status_code != 202 or again.json()["thread_id"] != first.json()["thread_id"]
    ):
        problems.append("a double click started two CVs")
    if slowest >= P95_LIMIT_S:
        problems.append(f"p95 of a start is {slowest:.2f} s")
    return Report(dict(statuses), slowest, problems)


def main() -> int:
    env = os.environ
    with httpx.Client(timeout=30) as client:
        report = drill(
            client,
            env["DRILL_API_URL"],
            env["DRILL_SUPABASE_URL"],
            env["DRILL_PUBLISHABLE_KEY"],
            env["DRILL_USERS"].split(","),
            env["DRILL_PASSWORD"],
        )
    print(f"statuses {report.statuses}, p95 {report.p95_s:.2f} s")
    for problem in report.problems:
        print(f"FAIL {problem}")
    return 1 if report.problems else 0


if __name__ == "__main__":
    sys.exit(main())
