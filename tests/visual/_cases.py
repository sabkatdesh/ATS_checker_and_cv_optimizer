"""Which template/persona pairs are locked by visual baselines, and how a case is rendered."""

import json
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageChops

from app.rendering.engine import RenderInput, render_pdf
from app.rendering.manifest import TemplateManifest
from app.rendering.photo import photo_data_uri, process_photo
from app.rendering.registry import load_registry
from scripts.build_thumbnails import persona_for

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "cv_view"
BASELINES = Path(__file__).resolve().parent / "baselines"
DPI = 100
MAX_DIFF_FRACTION = 0.005  # share of pixels allowed to differ
PIXEL_TOLERANCE = 16  # per-pixel difference (of 255) that counts as different
EXTRA_PERSONAS = ("torture", "fresher-short", "govt-bn")  # long tokens, one page, Bangla


def cases() -> list[tuple[str, str]]:
    out = []
    for m in load_registry().active():
        for persona in dict.fromkeys([persona_for(m), *EXTRA_PERSONAS]):
            out.append((m.id, persona))
    return out


def render_pages(m: TemplateManifest, persona: str) -> list[Image.Image]:
    view = json.loads((FIXTURES / f"{persona}.json").read_text(encoding="utf-8"))
    photo = None
    if m.photo != "none":
        photo = photo_data_uri(
            process_photo((ROOT / "tests/fixtures/photos/a.png").read_bytes()).webp
        )
    pdf = render_pdf(RenderInput(m, view, view["locale"], m.accent.default, photo)).pdf
    doc = pdfium.PdfDocument(pdf)
    return [doc[i].render(scale=DPI / 72).to_pil().convert("L") for i in range(len(doc))]


def baseline_path(template_id: str, persona: str, page: int) -> Path:
    return BASELINES / template_id / f"{persona}-p{page}.png"


def differing_fraction(a: Image.Image, b: Image.Image) -> float:
    """Share of pixels whose grey value differs by more than PIXEL_TOLERANCE."""
    mask = ImageChops.difference(a, b).point(lambda v: 255 if v > PIXEL_TOLERANCE else 0)
    return mask.histogram()[255] / (a.width * a.height)
