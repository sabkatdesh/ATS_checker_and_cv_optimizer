"""Preview rendering budget: p95 < 1.5 s and p50 < 0.8 s for a two-page CV (Linux only)."""

import statistics
import sys

import pytest

from scripts.bench_render import P50_BUDGET_S, P95_BUDGET_S, measure, percentile, summary

pytestmark = [
    pytest.mark.bench,
    pytest.mark.skipif(sys.platform != "linux", reason="timings are only meaningful on Linux"),
]


def test_cache_miss_render_is_within_budget() -> None:
    times = measure(n=24, warmup=5)
    print(summary(times))  # noqa: T201
    assert percentile(times, 0.95) < P95_BUDGET_S, summary(times)
    assert statistics.median(times) < P50_BUDGET_S, summary(times)
