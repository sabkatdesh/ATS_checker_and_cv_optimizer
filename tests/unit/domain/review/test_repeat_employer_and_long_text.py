"""Two roles at one employer, and restoring text longer than a model is allowed to write."""

from datetime import date
from typing import Any

from app.domain.cv.rewrite import RewrittenCV
from app.domain.cv.universal_cv import UniversalCVStructured
from app.domain.review.apply import apply_review
from app.domain.review.claims import view_claims
from app.domain.review.lines import build_lines
from app.domain.review.models import ReviewState
from app.domain.trust.claims import build_evidence
from app.domain.trust.matching import find_unsupported
from app.domain.trust.report import TrustReport
from tests.unit.domain.review.helpers import review


def _role(title: str, start: date, end: date) -> dict[str, Any]:
    return {
        "job_title": title,
        "company_name": "Acme",
        "start_date": start,
        "end_date": end,
        "responsibilities": [f"Worked as {title}"],
    }


SENIOR = _role("Senior Developer", date(2022, 1, 1), date(2024, 12, 1))
JUNIOR = _role("Developer", date(2019, 1, 1), date(2021, 12, 1))


def _data(*roles: dict[str, Any], summary: str = "Engineer.") -> dict[str, Any]:
    return {
        "meta": {"full_name": "T", "email": "t@example.com"},
        "professional_summary": summary,
        "work_experience": list(roles),
    }


def test_a_promotion_at_one_employer_raises_no_date_claims():
    source = UniversalCVStructured.model_validate(_data(SENIOR, JUNIOR))
    for order in ((SENIOR, JUNIOR), (JUNIOR, SENIOR)):
        output = RewrittenCV.model_validate(_data(*order))
        flagged, _ = find_unsupported(build_evidence(source, None), output)
        assert flagged == []


def test_a_changed_date_points_at_its_own_role_and_removing_it_spares_the_other():
    source = UniversalCVStructured.model_validate(_data(SENIOR, JUNIOR))
    moved = {**JUNIOR, "start_date": date(2018, 1, 1)}
    output = RewrittenCV.model_validate(_data(SENIOR, moved))
    evidence = build_evidence(source, None)
    flagged, _ = find_unsupported(evidence, output)
    report = TrustReport(status="fail", unsupported_claims=flagged)
    lines = build_lines(source, output)

    [claim] = view_claims(report, evidence, output, lines, ReviewState())

    [target] = [x for x in lines if x.id == claim.line_id]
    assert (target.field, target.state) == ("start_date", "changed")
    assert "Senior" not in target.label


def test_restoring_a_summary_longer_than_the_model_limit():
    long = "I build things. " * 100  # 1600 characters; profiles have no cap
    source = UniversalCVStructured.model_validate(_data(JUNIOR, summary=long))
    output = RewrittenCV.model_validate(_data(JUNIOR, summary="Short and sharp."))
    [line] = [x for x in build_lines(source, output) if x.section == "professional_summary"]

    current = apply_review(source, output, review(**{line.id: "rejected"}))

    assert current.professional_summary == long
    assert RewrittenCV.restored(current.model_dump()).professional_summary == long


def test_two_lines_inventing_the_same_number_each_need_a_decision():
    source = UniversalCVStructured.model_validate(_data(JUNIOR))
    both = {**JUNIOR, "responsibilities": ["Cut costs by 40%", "Raised sales by 40%"]}
    output = RewrittenCV.model_validate(_data(both))
    evidence = build_evidence(source, None)
    flagged, _ = find_unsupported(evidence, output)
    report = TrustReport(status="fail", unsupported_claims=flagged)
    lines = build_lines(source, output)

    claims = view_claims(report, evidence, output, lines, ReviewState())

    assert len(claims) == 2
    assert len({c.id for c in claims}) == len({c.line_id for c in claims}) == 2
