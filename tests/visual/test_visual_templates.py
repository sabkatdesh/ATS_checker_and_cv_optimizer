"""Pixel comparison of every template against baselines rendered on Linux.

Baselines come from WSL Ubuntu or CI (see docs/visual-baselines.md); Windows renders differ in
anti-aliasing, so this test only runs on Linux.
"""

import sys

import pytest
from PIL import Image, ImageChops

from app.rendering.registry import load_registry
from tests.visual._cases import (
    MAX_DIFF_FRACTION,
    baseline_path,
    cases,
    differing_fraction,
    render_pages,
)

pytestmark = [
    pytest.mark.visual,
    pytest.mark.skipif(
        sys.platform != "linux", reason="baselines are rendered on Linux (WSL Ubuntu or CI)"
    ),
]
OUT = baseline_path("_out", "x", 1).parent


@pytest.mark.parametrize(("template_id", "persona"), cases())
def test_template_matches_its_baseline(template_id: str, persona: str) -> None:
    pages = render_pages(load_registry().get(template_id), persona)
    for number, page in enumerate(pages, start=1):
        path = baseline_path(template_id, persona, number)
        assert path.exists(), f"no baseline {path.name}: run scripts/update_visual_baselines.py"
        baseline = Image.open(path).convert("L")
        assert baseline.size == page.size, f"{path.name}: page size changed"
        fraction = differing_fraction(baseline, page)
        if fraction > MAX_DIFF_FRACTION:
            OUT.mkdir(parents=True, exist_ok=True)
            page.save(OUT / f"{template_id}-{persona}-p{number}.new.png")
            ImageChops.difference(baseline, page).save(
                OUT / f"{template_id}-{persona}-p{number}.diff.png"
            )
        assert fraction <= MAX_DIFF_FRACTION, f"{path.name}: {fraction:.2%} of pixels changed"
    assert not baseline_path(template_id, persona, len(pages) + 1).exists(), "page count shrank"
