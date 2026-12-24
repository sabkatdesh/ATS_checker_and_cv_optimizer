"""cv_sessions v2 statuses and the legacy status strings the API still returns (E5)."""

from typing import Literal, get_args

V2Status = Literal[
    "draft",
    "queued",
    "running",
    "awaiting_input",
    "succeeded",
    "failed",
    "cancelled",
    "expired",
    "ineligible",
]
AwaitingKind = Literal["questions", "cover_letter_options"]
V2_STATUSES: tuple[str, ...] = get_args(V2Status)
TERMINAL_STATUSES: frozenset[str] = frozenset(
    {"succeeded", "failed", "cancelled", "expired", "ineligible"}
)

_AWAITING = {
    "questions": "awaiting_hitl",
    "cover_letter_options": "awaiting_cover_letter_options",
}
# draft/queued have no legacy string; the frontend keeps polling on "running".
_PLAIN = {
    "draft": "running",
    "queued": "running",
    "running": "running",
    "succeeded": "complete",
    "failed": "error",
}


def legacy_status(status: V2Status | str, awaiting_kind: str | None) -> str:
    """Statuses the old API had no word for pass through; an unknown status or awaiting kind
    reads as running, so a client never meets a raw value and keeps polling."""
    if status == "awaiting_input":
        return _AWAITING.get(awaiting_kind or "", "running")
    return _PLAIN.get(status, status if status in V2_STATUSES else "running")
