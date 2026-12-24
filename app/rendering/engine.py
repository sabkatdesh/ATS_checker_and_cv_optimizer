"""CV -> HTML -> PDF. Pure and deterministic: the same input gives the same bytes."""

import hashlib
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any

from weasyprint import HTML
from weasyprint.text.fonts import FontConfiguration

from app.rendering.css_scale import scale_css
from app.rendering.fetcher import AllowlistFetcher
from app.rendering.i18n import PERSONAL_LABELS, TITLES, format_range
from app.rendering.jinja_env import shared_env
from app.rendering.manifest import CompactStep, TemplateManifest
from app.rendering.registry import REPO_ROOT

TEMPLATES_ROOT = REPO_ROOT / "templates"
FIXED_DATE = "2000-01-01T00:00:00+00:00"  # PDF metadata must not carry the render time
# fontTools stamps subset fonts with the current time unless this is set; without it two renders
# of the same input differ by a byte.
os.environ.setdefault("SOURCE_DATE_EPOCH", "946684800")
_FONT_WEIGHTS: dict[str, list[int]] = {
    "Inter": [400, 500, 600, 700],
    "InterTight": [500, 600, 700],
    "SourceSerif": [400, 600, 700],
    "SourceSerifDisplay": [600, 700],
    "Fraunces": [300, 400, 600],
    "NotoSansBengali": [400, 500, 600, 700],
    "NotoSerifBengali": [400, 500, 600, 700],
    "HindSiliguri": [400, 500, 600, 700],
}
_ALL_KEYS = (
    "summary",
    "experience",
    "projects",
    "education",
    "skills",
    "certifications",
    "licenses",
    "clinical_practice",
    "trade_qualifications",
    "publications",
    "grants",
    "teaching",
    "awards",
    "volunteering",
    "languages",
)


@dataclass(frozen=True)
class RenderInput:
    template: TemplateManifest
    view: dict[str, Any]  # app.rendering.view_model.build_view(...)
    locale: str  # "en" or "bn"
    accent: str  # already validated against the template palette
    photo_data_uri: str | None = None
    scale: CompactStep | None = None


@dataclass(frozen=True)
class PdfResult:
    pdf: bytes
    page_count: int
    engine_log: list[str] = field(default_factory=list)  # WeasyPrint messages; never sent to users


def _initials(name: str) -> str:
    parts = [p for p in re.split(r"\s+", name.replace("Dr. ", "")) if p]
    return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")) if parts else "?"


def _context(inp: RenderInput) -> dict[str, Any]:
    m, view, lang = inp.template, inp.view, inp.locale
    titles = {**TITLES[lang], **m.title_overrides.get(lang, {})}
    contact = view["contact"]
    items = [
        {"kind": k, "text": contact[k]} for k in ("email", "phone", "location") if contact.get(k)
    ]
    items += [{"kind": "link", "text": link["label"]} for link in contact.get("links", [])]
    return {
        "cv": view,
        "lang": lang,
        "accent": inp.accent,
        "tpl": m.id,
        "order": m.section_order,
        "side": m.sidebar_sections,
        "contact_items": items,
        "initials": _initials(view["name"]),
        "PL": PERSONAL_LABELS[lang],
        "bilingual": m.bilingual_headings,
        "TBN": TITLES["bn"],
        "TEN": TITLES["en"],
        "title": lambda key: titles[key],
        "has": lambda key: bool(view.get(key)),
        "daterange": lambda a, b: format_range(a, b, lang),
        "photo_src": inp.photo_data_uri if m.photo != "none" else None,
        "font_faces": [(f, _FONT_WEIGHTS[f]) for f in dict.fromkeys(m.fonts.values())],
    }


def render_html(inp: RenderInput) -> str:
    env, ctx = shared_env(), _context(inp)
    css = env.get_template("_base.css").render(**ctx) + env.get_template(
        f"{inp.template.id}/style.css"
    ).render(**ctx)
    if inp.scale is not None:
        css = scale_css(css, inp.scale.font_scale, inp.scale.spacing_scale)
    html = env.get_template(f"{inp.template.id}/template.html").render(css=css, **ctx)
    meta = (
        f'<meta name="dcterms.created" content="{FIXED_DATE}">'
        f'<meta name="dcterms.modified" content="{FIXED_DATE}">'
    )
    if "<head>" not in html:
        raise ValueError("template has no <head>")
    return html.replace("<head>", "<head>" + meta, 1)


class _Collector(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage()[:200])


def render_pdf(inp: RenderInput) -> PdfResult:
    html = render_html(inp)
    log = logging.getLogger("weasyprint")
    collector = _Collector()
    log.addHandler(collector)
    try:
        document = HTML(
            string=html, base_url=str(TEMPLATES_ROOT) + "/", url_fetcher=AllowlistFetcher()
        ).render(font_config=FontConfiguration())
        identifier = hashlib.sha256(html.encode()).digest()[:16]
        pdf = document.write_pdf(pdf_identifier=identifier)
    finally:
        log.removeHandler(collector)
    return PdfResult(
        pdf=pdf, page_count=len(document.pages), engine_log=sorted(set(collector.messages))
    )
