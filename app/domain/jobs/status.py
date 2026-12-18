from typing import Literal

JobStatus = Literal[
    "queued",
    "running",
    "awaiting_input",
    "cancelling",
    "succeeded",
    "failed",
    "cancelled",
    "expired",
]

TERMINAL: frozenset[JobStatus] = frozenset({"succeeded", "failed", "cancelled", "expired"})

# Statuses that count toward a user's concurrency cap (paused jobs do not).
CAP_COUNTED: frozenset[JobStatus] = frozenset({"queued", "running", "cancelling"})
