"""Helpers for the legacy cancel route tests (/sessions/{id}/cancel)."""

from types import SimpleNamespace

from tests.fakes.backend import auth_header, start_headers
from tests.fakes.fake_auth import USER_A
from tests.fakes.job_worker import seed_job

JD = (
    "About the role: we are hiring a senior Python engineer to join our team. "
    "Responsibilities include building backend services. Requirements: five years of experience, "
    "strong skills, remote friendly. Benefits and salary are competitive. Candidates should apply. "
) * 3
RESUMES = [
    ("reply", {"user_qna": "answers"}, "questions"),
    ("cover-letter-options", {"tone": "formal", "length": "short"}, "cover_letter_options"),
]
# A finished session and the job status behind it.
FINISHED = [("succeeded", "succeeded"), ("failed", "failed"), ("ineligible", "succeeded")]
FINISHED += [("expired", "expired")]


def held(backend, status="running", kind=None, price=13):
    """A session with its hold and its job (running: claimed by a live worker)."""
    sid = backend.sessions.seed(USER_A, status=status, awaiting_kind=kind, price_credits=price)
    res = backend.credit_ops.reserve(USER_A, sid, price, f"reserve:{sid}")
    job_status = {"awaiting_input": "awaiting_input", "queued": "queued"}.get(status, "running")
    beat = backend.clock.now() if job_status == "running" else None
    seed_job(
        backend, USER_A, sid, job_status, awaiting_kind=kind, reservation_id=res, heartbeat_at=beat
    )
    return sid


def job_of(backend, sid):
    return backend.jobs.for_session(USER_A, sid)


def cancel(client, sid, headers=None):
    return client.post(f"/sessions/{sid}/cancel", headers=headers or auth_header())


def start(client):
    r = client.post("/sessions/start", json={"job_description": JD}, headers=start_headers())
    assert r.status_code == 202, r.text
    return r.json()["thread_id"]


def ledger(backend, sid):
    """(kind, delta_balance, delta_held) of the session's ledger rows, oldest first."""
    rows = [r for r in backend.credits.ledger_rows if r.get("session_id") == sid]
    return [(r["kind"], r["delta_balance"], r["delta_held"]) for r in rows]


def refunded(price):
    return [("reserve", 0, price), ("release", 0, -price)]


def kept(price, captured):
    return [
        ("reserve", 0, price),
        ("capture", -captured, -captured),
        ("release", 0, captured - price),
    ]


def eligible():
    return {
        "eligible": True,
        "eligibility": SimpleNamespace(score=70),
        "tailored_cv": {"full_name": "T"},
        "domain": "tech",
    }
