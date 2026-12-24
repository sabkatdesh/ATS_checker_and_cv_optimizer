"""Any set of decisions gives a valid CV, the same one every time."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.domain.cv.rewrite import RewrittenCV
from app.domain.review.apply import apply_review
from app.domain.review.lines import build_lines
from app.domain.review.models import LineDecision, ReviewState
from tests.pipeline.helpers import persona_cv
from tests.unit.domain.review.helpers import job, rewritten, source

PERSONAS = [
    "banker_mixed_bn",
    "electrician_trades",
    "fresh_graduate_sparse",
    "nurse_icu",
    "teacher_long",
    "teacher_volunteer",
    "tech_backend",
]
DECISION = st.one_of(
    st.sampled_from(["accepted", "rejected", "removed"]).map(lambda d: LineDecision(decision=d)),
    st.just(LineDecision(decision="edited", text="Edited by hand")),
)


@settings(max_examples=150, deadline=None)
@given(st.data())
def test_any_decisions_give_a_valid_cv(data):
    cv = rewritten(work_experience=[job(["Shipped it", "Wrote unit tests"])], education=[])
    lines = build_lines(source(), cv)
    chosen = data.draw(st.dictionaries(st.sampled_from([x.id for x in lines]), DECISION))
    state = ReviewState(lines=chosen)
    first = apply_review(source(), cv, state)
    assert isinstance(RewrittenCV.model_validate(first.model_dump()), RewrittenCV)
    assert apply_review(source(), cv, state) == first


@pytest.mark.parametrize("persona", PERSONAS)
def test_every_persona_round_trips(persona):
    original = persona_cv(persona)
    cv = RewrittenCV.model_validate(original.model_dump())
    lines = build_lines(original, cv)
    assert {x.state for x in lines} <= {"unchanged"}
    assert apply_review(original, cv, ReviewState()) == cv
    removed = ReviewState(lines={x.id: LineDecision(decision="removed") for x in lines})
    assert apply_review(original, cv, removed).meta == cv.meta
