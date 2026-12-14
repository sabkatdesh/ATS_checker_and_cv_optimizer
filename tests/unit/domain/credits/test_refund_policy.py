"""Stage-based refunds: how much of the price is captured, and how far a cancelled run got."""

from typing import get_args

import pytest

from app.config.credit_settings import PricingSettings
from app.domain.credits.pricing import PricingTable
from app.domain.credits.refund_policy import (
    Progress,
    RefundRules,
    When,
    cancel_progress,
    capture_amount,
)
from app.pipeline.hooks import NODE_STAGES

RULES = PricingTable.from_file(PricingSettings().file).refunds
PRICES = [8, 13, 20]


@pytest.mark.parametrize("price", PRICES)
@pytest.mark.parametrize("progress", get_args(Progress))
def test_succeeded_captures_the_price_and_failed_nothing(price, progress):
    assert capture_amount(price, "succeeded", progress, RULES) == price
    assert capture_amount(price, "failed", progress, RULES) == 0


@pytest.mark.parametrize("price", PRICES)
@pytest.mark.parametrize("progress", get_args(Progress))
def test_ineligible_captures_the_analysis_fee(price, progress):
    assert capture_amount(price, "ineligible", progress, RULES) == 2


@pytest.mark.parametrize("outcome", ["cancelled", "expired"])
@pytest.mark.parametrize(("price", "after_rewrite"), [(8, 4), (13, 6), (20, 10)])
def test_capture_matrix_for_stopped_runs(outcome, price, after_rewrite):
    assert capture_amount(price, outcome, "not_analysed", RULES) == 0
    assert capture_amount(price, outcome, "analysed", RULES) == 2
    assert capture_amount(price, outcome, "rewrite_started", RULES) == after_rewrite


def test_analysis_fee_is_capped_at_the_price():
    assert capture_amount(1, "ineligible", "analysed", RULES) == 1
    assert capture_amount(1, "cancelled", "analysed", RULES) == 1


def test_refund_ratio_has_no_float_rounding_error():
    rules = RefundRules(analysis_fee=2, after_rewrite_refund_ratio=0.07)
    # 100 * 0.07 is 7.000000000000001 as a float; the refund must be 7, not 8.
    assert capture_amount(100, "cancelled", "rewrite_started", rules) == 93


_NOT, _DONE, _REWRITE = "not_analysed", "analysed", "rewrite_started"

# node -> progress for (before, during, after), with no rewrite pass finished yet.
FIRST_PASS = {
    "jd_extract": (_NOT, _NOT, _NOT),
    "cv_snapshot": (_NOT, _NOT, _NOT),
    "eligibility": (_NOT, _NOT, _DONE),
    "gap_questions": (_DONE, _DONE, _DONE),
    "await_answers": (_DONE, _DONE, _DONE),
    "ats_score": (_DONE, _DONE, _DONE),
    "rewrite": (_DONE, _REWRITE, _REWRITE),
    "verify_claims": (_REWRITE, _REWRITE, _REWRITE),
    "revise_flagged": (_REWRITE, _REWRITE, _REWRITE),
    "cover_letter_options": (_REWRITE, _REWRITE, _REWRITE),
    "cover_letter": (_REWRITE, _REWRITE, _REWRITE),
}


def test_every_pipeline_node_is_covered():
    assert set(FIRST_PASS) == set(NODE_STAGES)


@pytest.mark.parametrize("node", list(NODE_STAGES))
@pytest.mark.parametrize("when", get_args(When))
def test_cancel_progress(node, when):
    expected = FIRST_PASS[node][get_args(When).index(when)]
    assert cancel_progress(node, when, 0) == expected


@pytest.mark.parametrize("when", get_args(When))
def test_ats_score_after_a_rewrite_pass_counts_as_rewrite_started(when):
    assert cancel_progress("ats_score", when, 1) == "rewrite_started"


def test_cancel_before_a_loop_back_rewrite_counts_as_rewrite_started():
    assert cancel_progress("rewrite", "before", 1) == "rewrite_started"


def test_unknown_node_is_not_analysed():
    assert cancel_progress("nope", "after", 0) == "not_analysed"
