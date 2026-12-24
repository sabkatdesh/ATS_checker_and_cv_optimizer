"""What still has no support after the person's decisions."""

from app.domain.questions.schemas import GapAnswers
from app.domain.review.apply import apply_review
from app.domain.review.claims import open_hard, view_claims
from app.domain.review.lines import build_lines
from app.domain.review.models import ReviewState
from app.domain.trust.claims import build_evidence
from app.domain.trust.matching import find_unsupported
from app.domain.trust.report import TrustReport, UnsupportedClaim
from tests.unit.domain.review.helpers import job, line, review, rewritten, source

CLAIM = "Cut costs by 40%"


def _cv():
    return rewritten(work_experience=[job([CLAIM, "Wrote unit tests"])])


def _views(state=None, answers=None, judge=()):
    cv, state = _cv(), state or ReviewState()
    evidence = build_evidence(source(), answers)
    flagged, _ = find_unsupported(evidence, cv)
    report = TrustReport(status="fail", unsupported_claims=[*flagged, *judge])
    current = apply_review(source(), cv, state)
    return view_claims(report, evidence, current, build_lines(source(), cv), state)


def test_an_unsupported_number_is_open_on_its_line():
    [claim] = _views()
    assert (claim.kind, claim.severity, claim.state) == ("number", "hard", "open")
    assert claim.line_id == line(_cv(), CLAIM).id
    assert open_hard([claim]) == 1


def test_rejecting_or_removing_the_line_resolves_it():
    line_id = line(_cv(), CLAIM).id
    for decision in ("rejected", "removed"):
        [claim] = _views(review(**{line_id: decision}))
        assert claim.state == "resolved"
        assert open_hard([claim]) == 0


def test_keeping_a_claim():
    [claim] = _views()
    [after] = _views(ReviewState(claims={claim.id: "kept"}))
    assert (after.id, after.state) == (claim.id, "kept")


def test_removed_counts_only_while_the_words_are_gone():
    [claim] = _views()
    state = ReviewState(claims={claim.id: "removed"})
    [still_there] = _views(state)
    assert still_there.state == "open"
    state.lines = review(**{claim.line_id: "rejected"}).lines
    [gone] = _views(state)
    assert gone.state == "removed"


def test_a_degree_claim_points_at_the_degree_line():
    education = [{"degree": "PhD", "field_of_study": "Physics", "institution": "Dhaka University"}]
    cv = rewritten(education=education)
    evidence = build_evidence(source(), None)
    flagged, _ = find_unsupported(evidence, cv)
    report = TrustReport(status="fail", unsupported_claims=flagged)
    lines = build_lines(source(), cv)
    claims = view_claims(report, evidence, cv, lines, ReviewState())
    degree = next(c for c in claims if c.kind == "degree")
    assert degree.line_id == line(cv, "PhD").id


def test_a_number_typed_by_the_person_is_from_you():
    line_id = line(_cv(), "Wrote unit tests").id
    claims = _views(review(**{line_id: ("edited", "Wrote 500 unit tests")}))
    typed = [c for c in claims if "500" in c.text]
    assert [c.state for c in typed] == ["from_you"]
    assert open_hard(claims) == 1  # the 40% is still the model's


def test_answers_count_as_evidence():
    assert _views(answers=GapAnswers(free_text="We cut costs by 40 percent")) == []


def test_a_judge_finding_stays_while_its_words_do():
    judge = UnsupportedClaim(
        text="Wrote unit tests",
        section="work_experience",
        kind="statement",
        reason="inflated",
        layer="judge",
        severity="soft",
    )
    claim = next(c for c in _views(judge=[judge]) if c.kind == "statement")
    assert claim.state == "open"
    line_id = line(_cv(), "Wrote unit tests").id
    after = _views(review(**{line_id: "removed"}), judge=[judge])
    assert next(c for c in after if c.kind == "statement").state == "resolved"
