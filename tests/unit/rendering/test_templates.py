"""Every production template renders every persona completely, in order, without warnings."""

import io
import re
from functools import cache
from pathlib import Path
from typing import Any

import pytest
from pypdf import PdfReader

from app.rendering.engine import PdfResult, RenderInput, render_html, render_pdf
from app.rendering.i18n import TITLES
from app.rendering.manifest import TemplateManifest
from app.rendering.photo import photo_data_uri, process_photo
from app.rendering.registry import load_registry
from tests.unit.rendering._render_helpers import FIXTURES, persona, text_of

REGISTRY = load_registry()
IDS = [m.id for m in REGISTRY.active()]
PERSONAS = sorted(p.stem for p in FIXTURES.glob("*.json"))
PHOTO = photo_data_uri(
    process_photo((Path(__file__).resolve().parents[2] / "fixtures/photos/a.png").read_bytes()).webp
)

# Section key -> a short probe string taken from the first entry (ASCII only: Bangla text is
# reordered by PDF extraction, so those entries are covered by the title checks instead).
PROBES = {
    "summary": lambda v: v["summary"],
    "experience": lambda v: v["experience"][0]["title"],
    "projects": lambda v: v["projects"][0]["title"],
    "education": lambda v: v["education"][0]["institution"],
    "skills": lambda v: v["skills"][0]["items"][0],
    "certifications": lambda v: v["certifications"][0]["name"],
    "licenses": lambda v: v["licenses"][0]["name"],
    "clinical_practice": lambda v: v["clinical_practice"][0]["setting"],
    "trade_qualifications": lambda v: v["trade_qualifications"][0]["name"],
    "publications": lambda v: v["publications"][0],
    "grants": lambda v: v["grants"][0]["title"],
    "teaching": lambda v: v["teaching"][0]["course"],
    "awards": lambda v: v["awards"][0]["title"],
    "volunteering": lambda v: v["volunteering"][0]["title"],
    "languages": lambda v: v["languages"][0]["name"],
}


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


@cache
def rendered(template_id: str, persona_id: str) -> tuple[PdfResult, str]:
    view = persona(persona_id)
    m = REGISTRY.get(template_id)
    inp = RenderInput(
        m, view, view["locale"], m.accent.default, PHOTO if m.photo != "none" else None
    )
    result = render_pdf(inp)
    return result, render_html(inp)


def present(view: dict[str, Any]) -> list[str]:
    return [k for k in PROBES if view.get(k)]


@pytest.mark.parametrize("persona_id", PERSONAS)
@pytest.mark.parametrize("template_id", IDS)
def test_renders_cleanly_and_keeps_every_section(template_id: str, persona_id: str) -> None:
    result, _ = rendered(template_id, persona_id)
    view = persona(persona_id)
    assert result.engine_log == [], result.engine_log
    assert 1 <= result.page_count <= 6
    text = norm(text_of(result.pdf))
    assert norm(view["name"].split()[0]) in text
    for key in present(view):
        probe = PROBES[key](view)
        if probe.isascii() and len(probe) > 3:
            words = " ".join(norm(probe).split()[:2])
            assert words in text, f"{template_id}/{persona_id}: {key} is missing ({words!r})"


@pytest.mark.parametrize("template_id", IDS)
def test_sections_follow_the_manifest_order(template_id: str) -> None:
    m: TemplateManifest = REGISTRY.get(template_id)
    view = persona("academic-long")
    _, html = rendered(template_id, "academic-long")
    found = re.findall(r'class="sec sec-([a-z_]+)', html)
    for group in (m.section_order, m.sidebar_sections):
        expected = [k for k in group if view.get(k)]
        assert [k for k in found if k in group] == expected, template_id


@pytest.mark.parametrize("template_id", [m.id for m in REGISTRY.active() if m.ats_safe])
@pytest.mark.parametrize("persona_id", ["tech-en", "banker-en", "academic-long"])
def test_ats_safe_text_reads_in_order(template_id: str, persona_id: str) -> None:
    result, _ = rendered(template_id, persona_id)
    m = REGISTRY.get(template_id)
    view = persona(persona_id)
    full = norm(text_of(result.pdf))
    assert norm(view["name"]) in full[:200]
    titles = {**TITLES["en"], **m.title_overrides.get("en", {})}
    cursor = 0
    for key in (k for k in m.section_order if view.get(k)):
        found = full.find(norm(titles[key]), cursor)
        assert found >= 0, f"{template_id}: heading {titles[key]!r} is out of order or missing"
        cursor = found + len(titles[key])


@pytest.mark.parametrize("template_id", IDS)
def test_bangla_cv_shows_bangla_headings(template_id: str) -> None:
    # PDF text extraction splits Bengali clusters, so the headings are checked in the HTML.
    result, html = rendered(template_id, "govt-bn")
    m = REGISTRY.get(template_id)
    titles = {**TITLES["bn"], **m.title_overrides.get("bn", {})}
    assert titles["summary"] in html and titles["experience"] in html
    assert result.engine_log == []


@pytest.mark.parametrize("template_id", [m.id for m in REGISTRY.active() if m.photo != "none"])
def test_photo_templates_embed_the_photo_or_a_monogram(template_id: str) -> None:
    with_photo, _ = rendered(template_id, "tech-en")
    images = sum(len(p.images) for p in PdfReader(io.BytesIO(with_photo.pdf)).pages)
    assert images >= 1
    m = REGISTRY.get(template_id)
    view = persona("tech-en")
    bare = render_pdf(RenderInput(m, view, "en", m.accent.default, None))
    assert sum(len(p.images) for p in PdfReader(io.BytesIO(bare.pdf)).pages) == 0
    if m.id != "bangla-first":  # that template leaves the photo space out; the others show initials
        initials = "".join(w[0] for w in (view["name"].split()[0], view["name"].split()[-1]))
        assert initials in text_of(bare.pdf)


@pytest.mark.parametrize("template_id", [m.id for m in REGISTRY.active() if m.photo == "none"])
def test_templates_without_photo_never_show_one(template_id: str) -> None:
    m = REGISTRY.get(template_id)
    result = render_pdf(RenderInput(m, persona("tech-en"), "en", m.accent.default, PHOTO))
    assert sum(len(p.images) for p in PdfReader(io.BytesIO(result.pdf)).pages) == 0


@pytest.mark.parametrize("template_id", IDS)
def test_every_palette_colour_renders(template_id: str) -> None:
    m = REGISTRY.get(template_id)
    for colour in m.accent.palette:
        html = render_html(RenderInput(m, persona("banker-en"), "en", colour, PHOTO))
        assert colour in html


@pytest.mark.parametrize("template_id", IDS)
def test_template_files_stay_small(template_id: str) -> None:
    for name in ("template.html", "style.css"):
        lines = (Path("templates/cv") / template_id / name).read_text(encoding="utf-8").splitlines()
        assert len(lines) <= 300, f"{template_id}/{name}"
