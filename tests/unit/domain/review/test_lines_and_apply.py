"""Pairing the source CV with the rewrite, and putting a person's decisions back together."""

import json

from app.domain.cv.rewrite import RewrittenCV
from app.domain.review.apply import apply_review
from app.domain.review.lines import build_lines
from app.domain.review.models import ReviewState
from tests.unit.domain.review.helpers import job, line, review, rewritten, source

NEW = "Built and ran the billing API"


def _cv() -> RewrittenCV:
    first = job([NEW, "Wrote unit tests", "Led a team of 9"])
    return rewritten(
        professional_summary="Backend engineer who ships.",
        skills={"hard_skills": ["sql", "Python", "Kafka"]},
        work_experience=[first],
        change_log=[{"section": "work_experience", "after": NEW, "reason": "Stronger verb"}],
    )


def test_each_change_is_named():
    cv = _cv()
    assert (line(cv, NEW).state, line(cv, NEW).before) == ("changed", "Built the billing API")
    assert line(cv, NEW).reason == "Stronger verb"
    assert line(cv, "Led a team of 9").state == "added"
    assert line(cv, "Kafka").state == "added"
    assert line(cv, "Wrote unit tests").state == "unchanged"
    removed = [x for x in build_lines(source(), cv) if x.state == "removed"]
    assert [(x.field, x.before) for x in removed] == [("entry", "Intern at Old Shop")]


def test_reorder_is_not_a_change():
    cv = rewritten(
        skills={"hard_skills": ["SQL", "Python"]},
        work_experience=[
            source().work_experience[1].model_dump(mode="json"),
            job(["Wrote unit tests", "Built the billing API"]),
        ],
    )
    assert {x.state for x in build_lines(source(), cv)} == {"unchanged"}


def test_no_decisions_returns_the_ai_cv_unchanged():
    assert apply_review(source(), _cv(), ReviewState()) == _cv()


def test_rejecting_everything_restores_source_facts():
    cv = _cv()
    changed = {x.id: "rejected" for x in build_lines(source(), cv) if x.state != "unchanged"}
    result = apply_review(source(), cv, review(**changed))
    assert result.professional_summary == "Backend engineer."
    assert sorted(result.skills.hard_skills, key=str.lower) == ["Python", "sql"]
    assert result.work_experience == source().work_experience


def test_a_removed_job_can_be_restored():
    cv = _cv()
    gone = next(x for x in build_lines(source(), cv) if x.field == "entry")
    result = apply_review(source(), cv, review(**{gone.id: "rejected"}))
    assert [w.company_name for w in result.work_experience] == ["Acme Ltd", "Old Shop"]


def test_edit_and_remove_a_line():
    cv = _cv()
    decisions = review(
        **{line(cv, NEW).id: ("edited", "Ran billing"), line(cv, "Led a team of 9").id: "removed"}
    )
    result = apply_review(source(), cv, decisions)
    assert result.work_experience[0].responsibilities == ["Ran billing", "Wrote unit tests"]


def test_ids_are_stable_and_unique():
    first, second = build_lines(source(), _cv()), build_lines(source(), _cv())
    assert [x.id for x in first] == [x.id for x in second]
    assert len({x.id for x in first}) == len(first)


def test_bangla_and_mixed_bullets_pair():
    before = "গ্রাহকদের হিসাব খোলা ও KYC যাচাই করা"
    after = "গ্রাহকদের হিসাব খোলা ও KYC যাচাই সম্পন্ন করা"
    src = source()
    src.work_experience[0].responsibilities = [before]
    cv = RewrittenCV.model_validate(json.loads(src.model_dump_json()))
    cv.work_experience[0].responsibilities = [after]
    changed = [x for x in build_lines(src, cv) if x.state == "changed"]
    assert [(x.before, x.after) for x in changed] == [(before, after)]
