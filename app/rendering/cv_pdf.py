"""CV PDF renderer behind the CvPdfRenderer port: the CV data in, PDF bytes out.

A thin adapter over the render engine (view model -> template -> WeasyPrint -> page-fit loop).
WeasyPrint on Windows needs the GTK runtime; on Linux: libpango-1.0-0 libpangoft2-1.0-0
libharfbuzz-subset0.
"""

from typing import Any

import structlog

from app.rendering.accent import validate_accent
from app.rendering.engine import RenderInput
from app.rendering.extras import RenderExtras
from app.rendering.overflow import render_with_overflow
from app.rendering.registry import load_registry
from app.rendering.view_model import build_view

_log = structlog.get_logger("render")
DEFAULT_TEMPLATE = "classic"


def _as_dict(cv_data: Any) -> dict[str, Any]:
    if hasattr(cv_data, "model_dump"):
        return dict(cv_data.model_dump(mode="json"))
    return dict(cv_data) if isinstance(cv_data, dict) else {}


class PDFGenerator:
    def render(
        self,
        cv_data: Any,
        template_id: str = DEFAULT_TEMPLATE,
        accent_color: str | None = None,
        bangla: bool = False,
        domain: str | None = None,  # kept for the port; each template fixes its own order
        extras: RenderExtras | dict[str, Any] | None = None,
        photo_data_uri: str | None = None,
    ) -> bytes:
        """Render `cv_data` (a model or dict). Raises RenderTooLong past six pages.

        An unknown template falls back to classic; an accent outside the template's palette
        falls back to the template default."""
        registry = load_registry()
        if not registry.has(template_id):
            _log.warning("render.unknown_template", template_id=str(template_id)[:40])
            template_id = DEFAULT_TEMPLATE
        manifest = registry.get(template_id)
        accent, warnings = validate_accent(accent_color, manifest.accent)
        locale = "bn" if bangla else "en"
        parsed = (
            extras
            if isinstance(extras, RenderExtras) or extras is None
            else (RenderExtras.model_validate(extras))
        )
        view = build_view(_as_dict(cv_data), locale, parsed)
        result = render_with_overflow(RenderInput(manifest, view, locale, accent, photo_data_uri))
        for warning in (*warnings, *result.warnings):
            _log.info("render.warning", code=warning, template_id=manifest.id)
        return result.pdf
