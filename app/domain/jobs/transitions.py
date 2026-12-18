from typing import Literal

from app.domain.jobs.status import JobStatus

JobEvent = Literal[
    "claim",
    "pause",
    "resume",
    "cancel",
    "confirm_cancel",
    "succeed",
    "fail",
    "expire",
    "requeue",
    "abandon",
    "unresume",
]


class IllegalTransition(Exception):
    def __init__(self, current: JobStatus, event: JobEvent) -> None:
        super().__init__(f"illegal job transition: {current} --{event}-->")
        self.current = current
        self.event = event


_TABLE: dict[tuple[JobStatus, JobEvent], JobStatus] = {
    ("queued", "claim"): "running",
    ("queued", "cancel"): "cancelled",
    ("queued", "fail"): "failed",
    ("running", "pause"): "awaiting_input",
    ("running", "cancel"): "cancelling",
    ("running", "succeed"): "succeeded",
    ("cancelling", "succeed"): "succeeded",
    ("running", "fail"): "failed",
    ("cancelling", "fail"): "failed",
    ("running", "requeue"): "queued",
    ("cancelling", "requeue"): "queued",
    ("cancelling", "confirm_cancel"): "cancelled",
    ("awaiting_input", "resume"): "queued",
    ("awaiting_input", "cancel"): "cancelled",
    ("awaiting_input", "expire"): "expired",
    ("cancelling", "cancel"): "cancelling",
    # A start whose enqueue failed: only a job no worker has claimed may be abandoned.
    ("queued", "abandon"): "failed",
    # A resume whose enqueue failed goes back to waiting, unless a worker claimed it already.
    ("queued", "unresume"): "awaiting_input",
}


def next_status(current: JobStatus, event: JobEvent) -> JobStatus:
    try:
        return _TABLE[(current, event)]
    except KeyError:
        raise IllegalTransition(current, event) from None


def sources(event: JobEvent) -> frozenset[JobStatus]:
    """Statuses from which `event` is legal (for WHERE status = ANY(...))."""
    return frozenset(frm for (frm, ev) in _TABLE if ev == event)
