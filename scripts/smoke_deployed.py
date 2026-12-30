"""A one-minute check of a deployed API. Prints names, codes and timings only: CI logs are public.

    python scripts/smoke_deployed.py --target staging|production

Reads SMOKE_API_URL, SMOKE_APP_ORIGIN and SMOKE_SHA. Staging also runs one generation (with the
fake model) and reads SMOKE_SUPABASE_URL, SMOKE_PUBLISHABLE_KEY, SMOKE_USER_EMAIL and
SMOKE_USER_PASSWORD. The test user needs a saved profile, accepted terms and credits.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import uuid
from dataclasses import dataclass

import httpx

JOB_POST = (
    "Data analyst. Build weekly reports, write SQL, keep dashboards current and explain the "
    "numbers to the sales team. Two years of experience with spreadsheets and SQL."
)
FOREIGN = "https://not-this-app.example"
ENDED = ("succeeded", "failed", "cancelled", "expired")


@dataclass(frozen=True)
class Target:
    api: str
    origin: str
    sha: str


def _cors_allows(client: httpx.Client, api: str, origin: str) -> bool:
    headers = {"Origin": origin, "Access-Control-Request-Method": "GET"}
    response = client.options(f"{api}/account", headers=headers)
    return response.headers.get("access-control-allow-origin") == origin


def check_public(client: httpx.Client, target: Target) -> list[str]:
    found = []
    health = client.get(f"{target.api}/health/deep")
    if health.status_code != 200:
        found.append(f"/health/deep answered {health.status_code}")
    elif health.json().get("release") != target.sha:
        found.append("release is not the expected commit")
    for path in ("/docs", "/openapi.json"):
        if client.get(f"{target.api}{path}").status_code != 404:
            found.append(f"{path} is served")
    if not _cors_allows(client, target.api, target.origin):
        found.append("CORS refuses the app")
    if _cors_allows(client, target.api, FOREIGN):
        found.append("CORS allows a foreign origin")
    return found


def check_generation(
    client: httpx.Client,
    target: Target,
    supabase_url: str,
    publishable_key: str,
    email: str,
    password: str,
    *,
    pause: float = 2.0,
) -> list[str]:
    signed_in = client.post(
        f"{supabase_url}/auth/v1/token?grant_type=password",
        headers={"apikey": publishable_key},
        json={"email": email, "password": password},
    )
    if signed_in.status_code != 200:
        return [f"sign-in answered {signed_in.status_code}"]
    auth = {"Authorization": f"Bearer {signed_in.json()['access_token']}"}

    def balance() -> int:
        return int(client.get(f"{target.api}/billing/balance", headers=auth).json()["balance"])

    before = balance()
    started = client.post(
        f"{target.api}/sessions/start",
        headers=auth | {"Idempotency-Key": uuid.uuid4().hex},
        json={"job_description": JOB_POST},
    )
    if started.status_code != 202:
        return [f"start answered {started.status_code}"]
    session, price = started.json()["thread_id"], int(started.json()["price"])

    status = ""
    for _ in range(90):
        status = client.get(f"{target.api}/sessions/{session}/status", headers=auth).json()[
            "status"
        ]
        if status in ENDED:
            break
        if status == "awaiting_hitl":
            client.post(
                f"{target.api}/sessions/{session}/reply", headers=auth, json={"skipped": True}
            )
        time.sleep(pause)
    if status != "succeeded":
        return [f"the generation ended as {status}"]

    found = []
    link = client.get(f"{target.api}/sessions/{session}/download?kind=cv", headers=auth)
    if link.status_code != 200:
        found.append(f"download answered {link.status_code}")
    elif not client.get(link.json()["url"]).content.startswith(b"%PDF"):
        found.append("the download is not a PDF")
    spent = before - balance()
    if spent != price:
        found.append(f"charged {spent}, quoted {price}")
    return found


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", choices=("staging", "production"), required=True)
    args = parser.parse_args(argv)
    env = os.environ
    target = Target(env["SMOKE_API_URL"], env["SMOKE_APP_ORIGIN"], env["SMOKE_SHA"])
    started = time.perf_counter()
    with httpx.Client(timeout=30) as client:
        found = check_public(client, target)
        if args.target == "staging" and not found:
            found = check_generation(
                client,
                target,
                env["SMOKE_SUPABASE_URL"],
                env["SMOKE_PUBLISHABLE_KEY"],
                env["SMOKE_USER_EMAIL"],
                env["SMOKE_USER_PASSWORD"],
            )
    for problem in found:
        print(f"FAIL {problem}")
    print(f"smoke {args.target}: {len(found)} problems, {time.perf_counter() - started:.0f} s")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
