"""The unit of work that runs in a render pool child: CV in, PDF and page images out."""

import time
from dataclasses import dataclass, field
from typing import Any

from app.rendering import raster
from app.rendering.engine import RenderInput
from app.rendering.overflow import render_with_overflow
from app.rendering.registry import load_registry
from app.rendering.watermark import apply_watermark


@dataclass(frozen=True)
class RenderJobInput:
    template_id: str
    view: dict[str, Any]
    locale: str
    accent: str  # already validated against the template palette
    photo_data_uri: str | None
    watermark: bool


@dataclass(frozen=True)
class RenderJobOutput:
    pdf: bytes | None  # None for a watermarked preview: the PDF is only for paid templates
    pages: list[bytes]
    thumbnail: bytes
    page_count: int
    render_ms: int
    warnings: list[str] = field(default_factory=list)


def run_render_job(job: RenderJobInput) -> RenderJobOutput:
    started = time.perf_counter()
    manifest = load_registry().get(job.template_id)
    fitted = render_with_overflow(
        RenderInput(manifest, job.view, job.locale, job.accent, job.photo_data_uri)
    )
    images = raster._render_pages(fitted.pdf, raster.PREVIEW_WIDTH)
    if job.watermark:
        images = [apply_watermark(img) for img in images]
    pages = [raster.to_webp(img, raster.PREVIEW_WIDTH) for img in images]
    thumbnail = raster.to_webp(images[0], raster.THUMB_WIDTH)
    return RenderJobOutput(
        pdf=None if job.watermark else fitted.pdf,
        pages=pages,
        thumbnail=thumbnail,
        page_count=fitted.page_count,
        render_ms=int((time.perf_counter() - started) * 1000),
        warnings=fitted.warnings,
    )


def warm_child() -> None:
    """Pool initializer: import and prime everything once, so no request pays for it."""
    from app.rendering.extras import RenderExtras
    from app.rendering.view_model import build_view

    manifest = load_registry().get("classic")
    view = build_view({"meta": {"full_name": "Warm Up"}}, "en", RenderExtras())
    render_with_overflow(RenderInput(manifest, view, "en", manifest.accent.default))
