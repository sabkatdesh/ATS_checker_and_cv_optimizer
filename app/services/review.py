"""A finished session's CV with the person's decisions on it: read it, and save new ones."""

from collections.abc import Mapping
from dataclasses import dataclass

from pydantic import ValidationError

from app.container import Container
from app.domain.ats.schemas import AtsMatch, compute_ats
from app.domain.cv.output_checks import strip_markup_text
from app.domain.cv.profile_to_cv import profile_to_universal_cv
from app.domain.cv.rewrite import MAX_STRING_CHARS, MAX_SUMMARY_CHARS, RewrittenCV
from app.domain.cv.universal_cv import UniversalCVStructured
from app.domain.review.apply import apply_review
from app.domain.review.claims import open_hard, view_claims
from app.domain.review.lines import build_lines
from app.domain.review.models import ClaimView, Line, LineDecision, ReviewState
from app.domain.text.invisible import strip_invisible
from app.domain.trust.claims import build_evidence
from app.domain.trust.report import TrustReport
from app.ports.repositories import JsonDict, SessionRow
from app.services.evidence import Evidence, load_evidence, source_profile
from app.services.previews import RerenderUnavailable, finished_session


class ReviewConflict(Exception):
    def __init__(self, rev: int) -> None:
        super().__init__("review conflict")
        self.rev = rev


class LineUnknown(Exception):
    pass


class ClaimUnknown(Exception):
    pass


class ClaimNotRemovable(Exception):
    """No line holds the claim: it can be kept, or fixed by editing."""


class TextInvalid(Exception):
    def __init__(self, line_id: str) -> None:
        super().__init__("text invalid")
        self.line_id = line_id


@dataclass(frozen=True)
class Reviewed:
    """Everything derived from one set of decisions."""

    session: SessionRow
    source: UniversalCVStructured
    ai: RewrittenCV
    state: ReviewState
    report: TrustReport | None
    evidence: Evidence | None
    lines: list[Line]
    current: RewrittenCV
    claims: list[ClaimView]


def _claims(
    source: UniversalCVStructured,
    current: RewrittenCV,
    lines: list[Line],
    state: ReviewState,
    report: TrustReport | None,
    evidence: Evidence | None,
) -> list[ClaimView]:
    if report is None or evidence is None:
        return []  # finished before evidence was kept: there is nothing to check against
    support = build_evidence(source, evidence.answers)
    return view_claims(report, support, current, lines, state)


def _derive(
    session: SessionRow,
    source: UniversalCVStructured,
    ai: RewrittenCV,
    state: ReviewState,
    report: TrustReport | None,
    evidence: Evidence | None,
) -> Reviewed:
    lines = build_lines(source, ai)
    current = apply_review(source, ai, state)
    claims = _claims(source, current, lines, state, report, evidence)
    return Reviewed(session, source, ai, state, report, evidence, lines, current, claims)


def open_claims_at_finish(
    profile: JsonDict,
    cv: JsonDict | None,
    report: TrustReport | None,
    evidence: Evidence | None,
) -> int:
    """How many hard claims the person still has to decide on a CV that was just written."""
    if cv is None or report is None or evidence is None:
        return 0
    source = profile_to_universal_cv(profile).cv
    ai = RewrittenCV.restored(cv)
    lines = build_lines(source, ai)
    return open_hard(_claims(source, ai, lines, ReviewState(), report, evidence))


def load(c: Container, user_id: str, session_id: str) -> Reviewed:
    session = finished_session(c, user_id, session_id)
    evidence = load_evidence(session)
    try:
        ai = RewrittenCV.restored(session.ai_cv or session.tailored_cv)
    except ValidationError:
        raise RerenderUnavailable from None
    if evidence is None:
        source: UniversalCVStructured = ai  # nothing recorded to compare with
    else:
        live = {} if session.source_cv else c.master_profiles.get_default(user_id) or {}
        source = profile_to_universal_cv(source_profile(session, live)).cv
    stored = session.trust_report or (session.pipeline_summary or {}).get("trust_report")
    report = TrustReport.model_validate(stored) if stored else None
    state = ReviewState.model_validate(session.accepted_changes or {})
    return _derive(session, source, ai, state, report, evidence)


def _checked_text(line: Line, decision: LineDecision) -> str:
    text = strip_markup_text(strip_invisible(decision.text or "")).strip()
    limit = MAX_SUMMARY_CHARS if line.section == "professional_summary" else MAX_STRING_CHARS
    if not line.editable or not text or len(text) > limit:
        raise TextInvalid(line.id)
    return text


def _line_changes(before: Reviewed, changes: Mapping[str, LineDecision | None]) -> ReviewState:
    known = {x.id: x for x in before.lines}
    state = before.state.model_copy(deep=True)
    for line_id, decision in changes.items():
        if line_id not in known:
            raise LineUnknown
        if decision is None:
            state.lines.pop(line_id, None)
        elif decision.decision == "edited":
            text = _checked_text(known[line_id], decision)
            state.lines[line_id] = LineDecision(decision="edited", text=text)
        else:
            state.lines[line_id] = LineDecision(decision=decision.decision)
    return state


def _claim_changes(
    before: Reviewed, state: ReviewState, changes: Mapping[str, str | None]
) -> ReviewState:
    known = {x.id: x for x in before.claims}
    lines = {x.id: x for x in before.lines}
    for claim_id, choice in changes.items():
        claim = known.get(claim_id)
        if claim is None:
            raise ClaimUnknown
        if choice is None:
            state.claims.pop(claim_id, None)
            continue
        if choice == "removed":
            if claim.line_id is None:
                raise ClaimNotRemovable
            line = lines[claim.line_id]
            # an unchanged line has no earlier text to go back to
            drop = "removed" if line.state == "unchanged" else "rejected"
            state.lines[line.id] = LineDecision(decision=drop)
        state.claims[claim_id] = "kept" if choice == "kept" else "removed"
    return state


def _score(evidence: Evidence | None, cv: RewrittenCV) -> AtsMatch | None:
    if evidence is None or evidence.ats is None or not evidence.ats.applies:
        return None
    return compute_ats(evidence.jd, cv)


def current_score(reviewed: Reviewed) -> AtsMatch | None:
    return _score(reviewed.evidence, reviewed.current)


def save(
    c: Container,
    user_id: str,
    session_id: str,
    rev: int,
    lines: Mapping[str, LineDecision | None],
    claims: Mapping[str, str | None],
) -> Reviewed:
    """Apply the changes if nobody saved since `rev`. Never charges."""
    before = load(c, user_id, session_id)
    session = before.session
    if rev != session.review_rev:
        raise ReviewConflict(session.review_rev)
    state = _claim_changes(before, _line_changes(before, lines), claims)
    after = _derive(session, before.source, before.ai, state, before.report, before.evidence)
    fields: JsonDict = {
        "accepted_changes": state.model_dump(mode="json"),
        "tailored_cv": after.current.model_dump(mode="json"),
        # With no report there is nothing to judge by: the lock stays as it was.
        "open_claims": open_hard(after.claims) if before.report else session.open_claims,
        "review_rev": rev + 1,
    }
    if session.ai_cv is None:
        fields["ai_cv"] = before.ai.model_dump(mode="json")
    score = _score(after.evidence, after.current)
    if score is not None:
        fields["score_after"] = score.score
    if after.current != before.current:
        fields["current_render_id"] = None  # that PDF shows the old words
    if not c.sessions.update_if_rev(user_id, session.id, rev, **fields):
        row = c.sessions.get(user_id, session.id)
        raise ReviewConflict(row.review_rev if row else rev)
    return load(c, user_id, session_id)
