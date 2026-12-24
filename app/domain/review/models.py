"""What a person sees and decides when reviewing a tailored CV."""

from typing import Literal

from pydantic import BaseModel, Field

from app.domain.trust.report import ClaimKind

Decision = Literal["accepted", "rejected", "edited", "removed"]
LineState = Literal["unchanged", "changed", "added", "removed"]
ClaimState = Literal["open", "kept", "removed", "resolved", "from_you"]


class Line(BaseModel):
    id: str
    section: str
    entry: str  # groups the lines of one job, degree and so on; "" outside entries
    label: str
    field: str  # "entry" for a whole entry that was added or removed
    before: str | None
    after: str | None
    state: LineState
    reason: str | None = None
    editable: bool = True


class LineDecision(BaseModel):
    decision: Decision
    text: str | None = None  # only for "edited"


class ReviewState(BaseModel):
    v: int = 1
    lines: dict[str, LineDecision] = Field(default_factory=dict)
    claims: dict[str, Literal["kept", "removed"]] = Field(default_factory=dict)


class ClaimView(BaseModel):
    id: str
    kind: ClaimKind
    reason: str
    text: str
    section: str
    severity: Literal["hard", "soft"]
    line_id: str | None
    state: ClaimState
