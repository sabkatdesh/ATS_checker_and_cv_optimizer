"""Real processes for the live suite: uvicorn on port 8010 and `python -m app.workers.worker`.

Every process gets the fake LLM and no cloud credentials, whatever `.env` says: nothing here can
make a paid call. Their output goes to one file each, which the tests read back.
"""

import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from tests.live._env import REDIS_APP_URL, ROOT, LiveEnv

API_PORT = 8010
API_URL = f"http://127.0.0.1:{API_PORT}"
# Short waits, so a lost worker is noticed in seconds. The reaper itself ticks every minute.
FAST: dict[str, str] = {
    "QUEUE__HEARTBEAT_S": "2",
    "QUEUE__STALE_AFTER_S": "10",
    "QUEUE__POLL_DELAY_S": "0.2",
}
_NO_CLOUD = {
    "AWS_ACCESS_KEY_ID": "none",
    "AWS_SECRET_ACCESS_KEY": "none",
    "AWS_EC2_METADATA_DISABLED": "true",
    "AZURE_OPENAI_ENDPOINT": "",
    "AZURE_OPENAI_KEY": "",
}
_DROPPED = ("AWS_PROFILE", "AWS_SESSION_TOKEN", "LLM__DEFAULT_MODEL", "SENTRY_DSN")


def latency(**steps: float) -> dict[str, str]:
    """The fake LLM's seconds per call; `every` is every step not named."""
    seconds = {("*" if step == "every" else step): s for step, s in steps.items()}
    return {"LLM__FAKE_LATENCY_S": json.dumps(seconds)}


def app_env(live: LiveEnv, **overrides: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in _DROPPED}
    env |= _NO_CLOUD
    env |= {
        "ENV": "dev",
        "LLM__DEFAULT_PROVIDER": "fake",
        "DB__DSN": live.remote.db_dsn.get_secret_value(),
        "DB__CONNECT_TIMEOUT_S": "30",
        # The session pooler takes 15 clients of one role: API 3, two workers 2 + 2 runs each.
        "DB__POOL_MAX": "3",
        "REDIS__URL": REDIS_APP_URL,
        # The suites start far more than one person may.
        "LIMITS__JOB_CREATIONS_PER_HOUR": "10000",
        "LIMITS__NEVER_PAID_DAILY_GENERATIONS": "10000",
        "LIMITS__API_PER_MIN_USER": "100000",
        "PYTHONUNBUFFERED": "1",
        "PYTHONIOENCODING": "utf-8",
    }
    return env | overrides


class Proc:
    def __init__(self, name: str, args: list[str], env: dict[str, str], out: Path) -> None:
        self.name = name
        self.out = out
        self._file = out.open("wb")
        self.popen = subprocess.Popen(  # noqa: S603 - our own interpreter and modules
            [sys.executable, *args],
            cwd=ROOT,
            env=env,
            stdout=self._file,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )

    @property
    def alive(self) -> bool:
        return self.popen.poll() is None

    def text(self) -> str:
        return self.out.read_text(encoding="utf-8", errors="replace")

    def events(self) -> list[dict[str, Any]]:
        found = []
        for line in self.text().splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict):
                found.append(row)
        return found

    def saw(self, event: str, **fields: Any) -> bool:
        return any(
            e.get("event") == event and all(e.get(k) == v for k, v in fields.items())
            for e in self.events()
        )

    def wait_event(self, event: str, timeout_s: float = 60) -> None:
        until(lambda: self.saw(event) or not self.alive, timeout_s, f"{self.name}: {event}")
        assert self.saw(event), f"{self.name} ended early: {tail(self)}"

    def kill(self) -> None:
        """`taskkill /F` with its children: no signal, no cleanup, as a crash or a lost host.
        /T because a Windows virtualenv's python.exe is a launcher of the real one."""
        if self.alive:
            if sys.platform == "win32":
                cmd = ["taskkill", "/F", "/T", "/PID", str(self.popen.pid)]
                subprocess.run(cmd, capture_output=True, check=False)  # noqa: S603
            else:
                self.popen.kill()
            self.popen.wait(timeout=20)
        if not self._file.closed:
            self._file.close()


def tail(proc: Proc) -> str:
    """Event names only: enough to see what happened, never a value."""
    return " | ".join(str(e.get("event"))[:80] for e in proc.events()[-12:])


def until(done: Callable[[], bool], timeout_s: float, what: str, every_s: float = 0.2) -> None:
    deadline = time.monotonic() + timeout_s
    while not done():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out after {timeout_s:.0f}s: {what}")
        time.sleep(every_s)


class Stack:
    """The processes of one test; `close` kills what is left."""

    def __init__(self, live: LiveEnv, out_dir: Path) -> None:
        self._live, self._dir = live, out_dir
        self.procs: list[Proc] = []

    def _start(self, name: str, args: list[str], env: dict[str, str]) -> Proc:
        out = self._dir / f"{name}-{len(self.procs)}.jsonl"
        proc = Proc(name, args, app_env(self._live, **env), out)
        self.procs.append(proc)
        return proc

    def api(self, **env: str) -> Proc:
        with socket.socket() as probe:  # never talk to somebody else's server
            assert probe.connect_ex(("127.0.0.1", API_PORT)), f"port {API_PORT} is taken"
        args = ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(API_PORT)]
        proc = self._start("api", args, env)

        def up() -> bool:
            assert proc.alive, f"the API ended early: {tail(proc)}"
            try:
                return httpx.get(f"{API_URL}/health", timeout=2).status_code == 200
            except httpx.TransportError:
                return False

        until(up, 60, "the API to answer")
        return proc

    def worker(self, **env: str) -> Proc:
        proc = self._start("worker", ["-m", "app.workers.worker"], {"DB__POOL_MAX": "2", **env})
        proc.wait_event("worker.started")
        return proc

    def text(self) -> str:
        return "\n".join(p.text() for p in self.procs)

    def close(self) -> None:
        for proc in reversed(self.procs):
            proc.kill()
