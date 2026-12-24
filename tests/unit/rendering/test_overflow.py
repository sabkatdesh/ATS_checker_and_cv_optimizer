"""Overflow policy: compact steps, never truncate, warn above the target, hard ceiling."""

import copy
from typing import Any

import pypdfium2 as pdfium
import pytest

from app.rendering import overflow
from app.rendering.engine import RenderInput, render_pdf
from app.rendering.overflow import HARD_CEILING_PAGES, RenderTooLong, render_with_overflow
from app.rendering.registry import load_registry
from tests.unit.rendering._render_helpers import persona, text_of


def inp(view: dict[str, Any], template: str = "classic") -> RenderInput:
    m = load_registry().get(template)
    return RenderInput(m, view, "en", m.accent.default)


def grown(copies: int) -> dict[str, Any]:
    view = copy.deepcopy(persona("tech-en"))
    view["experience"] = view["experience"] * copies
    return view


def test_a_cv_that_fits_renders_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    monkeypatch.setattr(overflow, "render_pdf", lambda i: calls.append(i) or render_pdf(i))
    result = render_with_overflow(inp(persona("fresher-short")))
    assert len(calls) == 1 and result.page_count == 1 and result.warnings == []


def test_too_long_for_the_target_warns_and_keeps_every_entry() -> None:
    view = grown(4)
    result = render_with_overflow(inp(view))
    target = load_registry().get("classic").max_pages
    assert result.page_count > target
    assert any(
        w.startswith(f"pages_over_target:{result.page_count}:{target}") for w in result.warnings
    )
    assert text_of(result.pdf).count(view["experience"][0]["title"]) >= 4  # nothing truncated


def test_compact_step_is_used_when_it_makes_the_cv_fit(monkeypatch: pytest.MonkeyPatch) -> None:
    sizes: list[Any] = []
    real = render_pdf

    def fake(i: RenderInput):
        sizes.append(i.scale)
        r = real(i)
        # Pretend only the last compact step brings it under the limit.
        if (
            i.scale is not None
            and i is not None
            and len(sizes) == 1 + len(i.template.compact_steps)
        ):
            return type(r)(pdf=r.pdf, page_count=i.template.max_pages, engine_log=r.engine_log)
        return type(r)(pdf=r.pdf, page_count=i.template.max_pages + 1, engine_log=r.engine_log)

    monkeypatch.setattr(overflow, "render_pdf", fake)
    result = render_with_overflow(inp(persona("tech-en")))
    assert sizes[0] is None and all(s is not None for s in sizes[1:])
    assert result.page_count == load_registry().get("classic").max_pages and result.warnings == []


def test_more_than_the_hard_ceiling_raises() -> None:
    with pytest.raises(RenderTooLong) as err:
        render_with_overflow(inp(grown(14)))
    assert err.value.pages > HARD_CEILING_PAGES


def test_long_unbroken_tokens_stay_inside_the_page() -> None:
    view = copy.deepcopy(persona("tech-en"))
    view["summary"] = "x" * 140 + " https://example.com/" + "a" * 100
    view["experience"][0]["bullets"][0] = "ঢাকা" * 40
    result = render_with_overflow(inp(view))
    doc = pdfium.PdfDocument(result.pdf)
    for index in range(len(doc)):
        page = doc[index]
        width = page.get_width()
        text = page.get_textpage()
        boxes = [text.get_charbox(i) for i in range(text.count_chars())]
        right = max(b[2] for b in boxes if b[2] > 0)
        assert right < width - 25, f"page {index}: text reaches x={right:.0f} of {width:.0f}"


def test_only_one_job_renders_one_page() -> None:
    view = {**persona("fresher-short")}
    for key in ("projects", "education", "skills", "certifications", "languages", "awards"):
        view[key] = []
    assert render_with_overflow(inp(view)).page_count == 1
