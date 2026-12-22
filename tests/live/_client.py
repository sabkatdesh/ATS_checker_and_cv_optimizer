"""A signed-in user of the live API: the routes, polling, and a raw SSE reader."""

import json
import threading
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx

from tests.integration.test_pipeline_offline_fake import JD
from tests.live._procs import API_URL, until

TERMINAL = {"succeeded", "failed", "cancelled", "expired"}
LAST_EVENTS = {"done", "error", "cancelled"}
ANSWER = "I have run Kubernetes for two years."


@dataclass
class Frame:
    seq: int
    type: str
    data: dict[str, Any]
    at: float  # time.monotonic() when it arrived


class LiveUser:
    def __init__(self, user_id: str, token: str) -> None:
        self.id = user_id
        self._headers = {"Authorization": f"Bearer {token}"}
        self.http = httpx.Client(base_url=API_URL, headers=self._headers, timeout=60)

    def close(self) -> None:
        self.http.close()

    def post(self, path: str, body: dict[str, Any] | None = None, key: str | None = None):
        headers = {"Idempotency-Key": key} if key else {}
        return self.http.post(path, json=body or {}, headers=headers)

    def try_start(self, key: str | None = None, jd: str = JD, **body: Any) -> httpx.Response:
        payload = {"job_description": jd, **body}
        return self.post("/sessions/start", payload, key or str(uuid.uuid4()))

    def start(self, **kw: Any) -> tuple[str, str]:
        """(session id, job id)"""
        r = self.try_start(**kw)
        assert r.status_code == 202, r.text
        return r.json()["thread_id"], r.json()["job_id"]

    def reply(self, session_id: str, answer: str = ANSWER) -> httpx.Response:
        return self.post(f"/sessions/{session_id}/reply", {"user_qna": answer})

    def cancel(self, job_id: str) -> httpx.Response:
        return self.post(f"/jobs/{job_id}/cancel")

    def job(self, job_id: str, **params: Any) -> dict[str, Any]:
        r = self.http.get(f"/jobs/{job_id}", params=params)
        assert r.status_code == 200, r.text
        return dict(r.json())

    def wait(self, job_id: str, *statuses: str, timeout_s: float = 90) -> dict[str, Any]:
        """The job once it is in one of `statuses`; an unexpected end fails at once. For an ended
        or paused job this also waits for the event that says so: the job row moves first, then
        its session (and the settlement), then the event tells the client."""
        seen: dict[str, Any] = {}

        def there() -> bool:
            seen.clear()
            seen.update(self.job(job_id))
            if seen["status"] in TERMINAL and seen["status"] not in statuses:
                raise AssertionError(f"job ended {seen['status']} ({seen['error_code']})")
            return seen["status"] in statuses

        until(there, timeout_s, f"job {'/'.join(statuses)}")
        if seen["status"] in TERMINAL:
            until(lambda: self.last_event(job_id) in LAST_EVENTS, 20, "the last event")
        elif seen["status"] == "awaiting_input":
            until(lambda: self.last_event(job_id) == "question", 20, "the question")
        return seen

    def last_event(self, job_id: str) -> str | None:
        events = self.job(job_id, after_seq=0)["events"]
        return str(events[-1]["type"]) if events else None

    def wait_rewriting(self, job_id: str, timeout_s: float = 90) -> None:
        """The rewrite call itself has begun (its stage already starts with the first score)."""

        def there() -> bool:
            job = self.job(job_id)
            assert job["status"] not in TERMINAL, job["error_code"]
            return job["status"] == "running" and job["refund_progress"] == "rewrite_started"

        until(there, timeout_s, "the rewrite")

    def start_rewriting(self, **kw: Any) -> tuple[str, str]:
        """A generation taken past its question and into the rewrite."""
        session_id, job_id = self.start(**kw)
        self.wait(job_id, "awaiting_input")
        r = self.reply(session_id)
        assert r.status_code == 200, r.text
        self.wait_rewriting(job_id)
        return session_id, job_id

    def frames(self, job_id: str, last_id: int | None = None) -> Iterator[Frame]:
        """The event stream over its own connection; closing the generator drops it."""
        headers = dict(self._headers)
        if last_id is not None:
            headers["Last-Event-ID"] = str(last_id)
        timeout = httpx.Timeout(10, read=180)
        with (
            httpx.Client(base_url=API_URL, headers=headers, timeout=timeout) as http,
            http.stream("GET", f"/jobs/{job_id}/events") as r,
        ):
            assert r.status_code == 200
            assert r.headers["content-type"].startswith("text/event-stream")
            assert r.headers["x-accel-buffering"] == "no"
            fields: dict[str, str] = {}
            for line in r.iter_lines():
                if line.startswith(":"):
                    yield Frame(0, "ping", {}, time.monotonic())
                elif line:
                    name, _, value = line.partition(": ")
                    fields[name] = value
                elif fields:
                    data = json.loads(fields["data"])
                    yield Frame(int(fields["id"]), fields["event"], data, time.monotonic())
                    fields = {}


@dataclass
class Listener:
    """Reads a stream to its end on a thread, as an open page does."""

    user: LiveUser
    job_id: str
    frames: list[Frame] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def _read(self) -> None:
        try:
            for frame in self.user.frames(self.job_id):
                self.frames.append(frame)
        except Exception as exc:  # noqa: BLE001 - reported by the test
            self.errors.append(type(exc).__name__)

    def types(self) -> list[str]:
        return [f.type for f in self.frames]

    def join(self, timeout_s: float = 30) -> None:
        self._thread.join(timeout_s)
        assert not self._thread.is_alive(), "the stream is still open"
        assert self.errors == []
