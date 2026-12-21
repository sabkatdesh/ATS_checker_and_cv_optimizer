"""Seeded secrets and the channels they must never reach, for the privacy sweep.

`Leaks` holds the canaries and everything captured: the log (through the app's own
logging setup) and anything printed beside it, Sentry events, API replies, and each scene's
jobs, events and queue.
A `Scene` is one funded world whose CV, JD, answers and login token all carry canaries.
"""

import json
import re
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from io import StringIO
from typing import Any
from urllib.parse import quote, quote_plus

import httpx
import sentry_sdk
from pydantic import SecretStr

from app.container import Container
from app.domain.cv.universal_cv import UniversalCVStructured
from app.domain.jobs.status import TERMINAL
from app.ports.jobs import JobRow
from tests.fakes.backend import FakeBackend, auth_header
from tests.fakes.fake_auth import USER_A
from tests.fakes.job_worker import JobClient
from tests.integration.jobs.cancel_world import client
from tests.integration.jobs.reaper_world import reaper_world
from tests.integration.jobs.runner_world import draft, script
from tests.pipeline.helpers import persona_profile, tech_jd

RUN = uuid.uuid4().hex[:12]
_DIGITS = f"{uuid.uuid4().int % 10**8:08d}"

CV = f"CANARY-CV-{RUN}"
JD = f"CANARY-JD-{RUN}"
ANSWER = f"CANARY-ANSWER-{RUN}"
ERR = f"CANARY-ERR-{RUN}"
EMAIL = f"Jane.Canary+{RUN}@canary-mail.example.com"
PHONE = f"+880 17{_DIGITS[:2]}-{_DIGITS[2:]}"
TOKEN = f"eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ{RUN}In0.c2lnbmF0dXJl{RUN}"
DSN_PW = f"CANARY-DSN-{RUN}"
REDIS_PW = f"CANARY-REDIS-{RUN}"
DSN = f"postgresql://app_user:{DSN_PW}@db.internal.example/postgres"
REDIS = f"rediss://:{REDIS_PW}@cache:6380/0"
CANARIES = (CV, JD, ANSWER, ERR, EMAIL, PHONE, TOKEN, DSN_PW, REDIS_PW, _DIGITS)

SECRETS = f"{CV} {JD} {EMAIL} {PHONE} Bearer {TOKEN} {DSN} {REDIS}"
FAILURE = f"{ERR} while reading {SECRETS}"  # the text of every injected error
CV_TEXT = f"{CV} Backend engineer, {EMAIL}, {PHONE}. Bearer {TOKEN} {DSN} {REDIS}. " * 3
JD_TEXT = (
    "About the role: we are hiring a senior Python engineer to join our team. "
    "Responsibilities include building backend services. Requirements: five years of experience, "
    "strong skills, remote friendly. Benefits and salary are competitive. Candidates should apply. "
) * 3 + SECRETS
ANSWER_TEXT = f"I ran Kubernetes in production. {ANSWER} {EMAIL} {PHONE}"


def variants(canary: str) -> set[str]:
    """How a value may turn up in output, compared case-insensitively."""
    escaped = json.dumps(canary)[1:-1]
    return {v.lower() for v in (canary, quote(canary), quote_plus(canary), escaped)}


def assert_clean(channel: str, text: str) -> None:
    low = text.lower()
    for canary in CANARIES:
        for variant in variants(canary):
            at = low.find(variant)
            assert at < 0, f"{channel} leaks {canary!r}: ...{text[max(0, at - 200) : at + 80]}"


def seeded_steps(**extra: Any) -> dict[str, list[Any]]:
    """A run whose extracted JD and rewritten CV quote the inputs, as real ones do."""
    jd = tech_jd().model_copy(update={"job_title": JD, "summary": JD_TEXT})
    cv = draft().model_copy(update={"professional_summary": f"Engineer {CV} {EMAIL}"})
    return {**script(jd_extract=[jd], rewrite=[cv, cv]), **extra}


@dataclass
class Scene:
    name: str
    backend: FakeBackend
    c: Container
    tc: JobClient
    leaks: "Leaks"

    def call(
        self,
        method: str,
        path: str,
        *,
        token: str | None = TOKEN,
        holds_cv: bool = False,
        **kw: Any,
    ) -> httpx.Response:
        """An API call whose reply is captured; holds_cv=True: a reply made to hold the CV."""
        headers = {**(auth_header(token) if token else {}), **kw.pop("headers", {})}
        r = self.tc.request(method, path, headers=headers, **kw)
        if not holds_cv:
            self.leaks.replies.append((f"{self.name}: {method} {path}", r))
        return r

    def start(self, expect: int = 202, **body: Any) -> httpx.Response:
        r = self.call(
            "POST",
            "/sessions/start",
            json={"job_description": JD_TEXT, **body},
            headers={"Idempotency-Key": str(uuid.uuid4())},
        )
        assert r.status_code == expect, r.text
        return r

    def start_job(self, **body: Any) -> JobRow:
        return self.job(self.start(**body).json()["job_id"])

    def import_job(self) -> JobRow:
        r = self.call("POST", "/profile/import-cv", json={"cv_text": CV_TEXT})
        assert r.status_code == 202, r.text
        return self.job(r.json()["job_id"])

    def job(self, job_id: str) -> JobRow:
        return self.backend.jobs.rows[job_id]

    def replay(self, job: JobRow) -> str:
        """Every way a client reads a job: the poll, the poll's events and the SSE stream."""
        for path in (f"/jobs/{job.id}", f"/jobs/{job.id}?after_seq=0"):
            assert self.call("GET", path).status_code == 200
        r = self.call("GET", f"/jobs/{job.id}/events")
        assert r.status_code == 200 and "event: " in r.text
        return r.text


@dataclass
class Leaks:
    log: StringIO
    sentry: list[dict[str, Any]]
    dsn: SecretStr
    printed: Callable[[], str]
    scenes: list[Scene] = field(default_factory=list)
    replies: list[tuple[str, httpx.Response]] = field(default_factory=list)

    def scene(self, name: str, steps: dict[str, list[Any]] | None = None) -> Scene:
        backend, c = reaper_world(steps if steps is not None else seeded_steps())
        fast = c.settings.queue.model_copy(
            update={"cancel_watch_s": 0.05, "cancel_db_poll_s": 0.05}
        )
        c.settings = c.settings.model_copy(update={"sentry_dsn": self.dsn, "queue": fast})
        backend.auth.tokens[TOKEN] = USER_A
        profile = persona_profile()
        profile |= {"full_name": f"Jane {CV}", "email": EMAIL, "phone": PHONE, "summary": CV_TEXT}
        backend.master_profiles.upsert_default(USER_A, profile)
        scene = Scene(name, backend, c, client(c), self)  # type: ignore[arg-type]
        self.scenes.append(scene)
        return scene

    def jobs(self) -> list[tuple[Scene, JobRow]]:
        return [(s, job) for s in self.scenes for job in s.backend.jobs.rows.values()]

    def events(self) -> list[tuple[Scene, Any]]:
        return [(s, e) for s, job in self.jobs() for e in s.backend.job_events.after(job.id, 0)]

    def log_events(self) -> set[str]:
        lines = [json.loads(line) for line in self.log.getvalue().splitlines()]
        return {line["event"] for line in lines}

    def assert_nothing_leaked(self) -> None:
        sentry_sdk.flush()
        assert self.log.getvalue(), "no log was captured"
        assert_clean("log", self.log.getvalue())
        printed = self.printed()
        assert printed == "", f"printed past the log handler: {len(printed)} characters"
        for event in self.sentry:
            assert_clean("sentry", json.dumps(event, default=str, ensure_ascii=False))
        for where, r in self.replies:
            assert_clean(where, f"{r.text} {r.headers}")
        for scene, event in self.events():
            assert_clean(f"{scene.name}: event {event.type}", repr(event))
        for scene, job in self.jobs():
            self._check_job(scene, job)
        for scene in self.scenes:
            for arq_id, entry in scene.backend.queue._entries.items():  # noqa: SLF001
                _check_delivery(arq_id, asdict(entry))

    def _check_job(self, scene: Scene, job: JobRow) -> None:
        if job.status in TERMINAL:
            assert job.input is None, f"{scene.name}: a {job.status} job kept its input"
        assert job.result is None, f"{scene.name}: the result was never cleared"
        assert_clean(f"{scene.name}: job row", repr({**asdict(job), "input": None}))
        assert job.error_code is None or re.fullmatch(r"[A-Z_]+", job.error_code)


def _check_delivery(arq_id: str, entry: dict[str, Any]) -> None:
    """A queued task carries the job's id and its seq, nothing else."""
    assert set(entry) == {"task", "job_id", "run_at", "enqueue_seq", "state"}
    assert str(uuid.UUID(entry["job_id"])) == entry["job_id"]
    assert isinstance(entry["enqueue_seq"], int)
    ids = f"{entry['job_id']}:{entry['enqueue_seq']}"
    assert arq_id in (ids, f"cancel:{ids}")


def raising(exc: BaseException) -> Callable[..., Any]:
    def fail(*args: Any, **kwargs: Any) -> Any:
        raise exc

    return fail


def araising(exc: BaseException) -> Callable[..., Any]:
    async def fail(*args: Any, **kwargs: Any) -> Any:
        raise exc

    return fail


def imported_profile() -> UniversalCVStructured:
    return UniversalCVStructured(domain="tech", professional_summary=CV_TEXT)
