"""Fit a CV to its template's page target without ever dropping content."""

from dataclasses import dataclass, field

from app.rendering.engine import PdfResult, RenderInput, render_pdf

HARD_CEILING_PAGES = 6


class RenderTooLong(Exception):
    """The CV needs more pages than any template allows, even fully compacted."""

    def __init__(self, pages: int) -> None:
        super().__init__(f"rendered pages exceed the limit: {pages}")
        self.pages = pages


@dataclass(frozen=True)
class FittedPdf:
    pdf: bytes
    page_count: int
    warnings: list[str] = field(default_factory=list)
    engine_log: list[str] = field(default_factory=list)


def _wrap(r: PdfResult, warnings: list[str]) -> FittedPdf:
    return FittedPdf(r.pdf, r.page_count, warnings, r.engine_log)


def render_with_overflow(inp: RenderInput) -> FittedPdf:
    """Render once; if over the target, retry with each compact step in order.

    Never truncates. Over target after every step: keep the most compact PDF and warn. More than
    HARD_CEILING_PAGES after every step: raise RenderTooLong.
    """
    target = inp.template.max_pages
    result = render_pdf(inp)
    if result.page_count <= target:
        return _wrap(result, [])
    for step in inp.template.compact_steps:
        result = render_pdf(RenderInput(**{**inp.__dict__, "scale": step}))
        if result.page_count <= target:
            return _wrap(result, [])
    if result.page_count > HARD_CEILING_PAGES:
        raise RenderTooLong(result.page_count)
    return _wrap(result, [f"pages_over_target:{result.page_count}:{target}"])
