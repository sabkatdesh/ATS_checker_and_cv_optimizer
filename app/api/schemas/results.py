from typing import Literal

from pydantic import BaseModel, Field

from app.domain.review.models import LineDecision

MAX_DECISIONS = 200


class ReviewPatch(BaseModel):
    """null undoes a decision."""

    rev: int = Field(ge=0)
    lines: dict[str, LineDecision | None] = Field(default_factory=dict, max_length=MAX_DECISIONS)
    claims: dict[str, Literal["kept", "removed"] | None] = Field(
        default_factory=dict, max_length=MAX_DECISIONS
    )
