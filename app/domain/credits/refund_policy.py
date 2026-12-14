"""How much of a reserved price is kept, by outcome and by how far the run got. Pure."""

import math
from fractions import Fraction
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Outcome = Literal["succeeded", "failed", "cancelled", "expired", "ineligible"]
Progress = Literal["not_analysed", "analysed", "rewrite_started"]
When = Literal["before", "during", "after"]

# Pipeline node names, spelled out here because the domain does not import the pipeline.
_PAST_REWRITE = frozenset(
    {"verify_claims", "revise_flagged", "cover_letter_options", "cover_letter"}
)
_PAST_ANALYSIS = frozenset({"gap_questions", "await_answers"})


class RefundRules(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    analysis_fee: int = Field(ge=0)
    after_rewrite_refund_ratio: float = Field(gt=0, le=1)


def capture_amount(
    price: int, outcome: Outcome, progress: Progress, rules: RefundRules, *, undelivered: int = 0
) -> int:
    """Credits to capture; the rest of the reservation goes back to the user.

    `undelivered` is the price of paid parts a successful run did not hand over.
    """
    if outcome == "succeeded":
        return max(0, price - undelivered)
    if outcome == "failed":
        return 0
    if outcome != "ineligible":
        if progress == "not_analysed":
            return 0
        if progress == "rewrite_started":
            # Exact decimal arithmetic: the refund is rounded up, in the user's favour.
            ratio = Fraction(str(rules.after_rewrite_refund_ratio))
            return price - math.ceil(price * ratio)
    return min(rules.analysis_fee, price)


def cancel_progress(node: str, when: When, rewrite_passes: int) -> Progress:
    """Progress of a run stopped `when` relative to `node`, after `rewrite_passes` rewrites."""
    if (
        node in _PAST_REWRITE
        or (node == "rewrite" and when != "before")
        or (node in ("ats_score", "rewrite") and rewrite_passes > 0)  # looped back
    ):
        return "rewrite_started"
    if (
        node in _PAST_ANALYSIS
        or (node == "eligibility" and when == "after")
        or node in ("ats_score", "rewrite")
    ):
        return "analysed"
    return "not_analysed"
