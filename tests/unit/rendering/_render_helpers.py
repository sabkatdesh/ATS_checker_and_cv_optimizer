"""Shared helpers for rendering tests."""

import json
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from app.rendering.engine import PdfResult, RenderInput, render_pdf
from app.rendering.registry import load_registry

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "cv_view"


def persona(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def render(template_id: str, view: dict[str, Any], locale: str = "en", **kw: Any) -> PdfResult:
    m = load_registry().get(template_id)
    return render_pdf(RenderInput(m, view, locale, kw.pop("accent", m.accent.default), **kw))


def text_of(pdf: bytes) -> str:
    import io

    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages)
