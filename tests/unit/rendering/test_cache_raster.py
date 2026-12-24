"""Cache key, raster widths, watermark, and the pool-child render job."""

import io

from PIL import Image

from app.rendering.cache_key import render_key
from app.rendering.raster import PREVIEW_WIDTH, THUMB_WIDTH, rasterise
from app.rendering.registry import load_registry
from app.rendering.render_job import RenderJobInput, run_render_job
from app.rendering.watermark import apply_watermark
from tests.unit.rendering._render_helpers import persona

M = load_registry().get("classic")
BASE = dict(
    user_id="u1",
    session_id="s1",
    manifest=M,
    cv={"a": 1, "b": [1, 2]},
    accent=M.accent.default,
    photo_sha256=None,
    locale="en",
    watermark=False,
    extras={},
)


def key(**over: object) -> str:
    return render_key(**{**BASE, **over})  # type: ignore[arg-type]


def test_key_is_stable_and_ignores_dict_order() -> None:
    assert key() == key(cv={"b": [1, 2], "a": 1}) and len(key()) == 64


def test_every_input_changes_the_key() -> None:
    base = key()
    other_manifest = M.model_copy(update={"version": M.version + 1})
    changes = [
        dict(user_id="u2"),
        dict(session_id="s2"),
        dict(cv={"a": 2}),
        dict(accent="#000000"),
        dict(photo_sha256="abc"),
        dict(locale="bn"),
        dict(watermark=True),
        dict(extras={"grants": [1]}),
        dict(manifest=other_manifest),
        dict(manifest=load_registry().get("elegant")),
    ]
    keys = {key(**c) for c in changes}
    assert base not in keys and len(keys) == len(changes)


def test_renderer_version_is_part_of_the_key(monkeypatch) -> None:
    before = key()
    monkeypatch.setattr("app.rendering.cache_key.RENDERER_VERSION", "other")
    assert key() != before


def job(**over: object) -> RenderJobInput:
    base = dict(
        template_id="classic",
        view=persona("fresher-short"),
        locale="en",
        accent=M.accent.default,
        photo_data_uri=None,
        watermark=False,
    )
    return RenderJobInput(**{**base, **over})  # type: ignore[arg-type]


def test_job_returns_pdf_pages_and_thumbnail_at_the_set_widths() -> None:
    out = run_render_job(job())
    assert out.pdf and out.page_count == len(out.pages) >= 1
    assert Image.open(io.BytesIO(out.pages[0])).width == PREVIEW_WIDTH
    assert Image.open(io.BytesIO(out.thumbnail)).width == THUMB_WIDTH
    assert Image.open(io.BytesIO(out.pages[0])).format == "WEBP"
    assert out.render_ms >= 0 and out.warnings == []


def test_watermarked_job_has_no_pdf_and_marked_pages() -> None:
    plain = run_render_job(job())
    marked = run_render_job(job(watermark=True))
    assert marked.pdf is None and marked.page_count == plain.page_count
    a = Image.open(io.BytesIO(plain.pages[0])).convert("L")
    b = Image.open(io.BytesIO(marked.pages[0])).convert("L")
    assert a.tobytes() != b.tobytes()
    assert Image.open(io.BytesIO(marked.thumbnail)).format == "WEBP"


def test_rasterise_page_count_matches_the_pdf() -> None:
    out = run_render_job(job(view=persona("academic-long")))
    assert len(rasterise(out.pdf or b"", 400)) == out.page_count


def test_watermark_keeps_size_and_darkens_some_pixels() -> None:
    img = Image.new("RGB", (600, 800), "white")
    marked = apply_watermark(img)
    assert marked.size == img.size and marked.convert("L").getextrema()[0] < 255


def test_watermark_covers_every_corner_of_the_page() -> None:
    marked = apply_watermark(Image.new("RGB", (1240, 1754), "white")).convert("L")
    for box in (
        (0, 0, 400, 500),
        (840, 0, 1240, 500),
        (0, 1254, 400, 1754),
        (840, 1254, 1240, 1754),
    ):
        assert marked.crop(box).getextrema()[0] < 250, box
