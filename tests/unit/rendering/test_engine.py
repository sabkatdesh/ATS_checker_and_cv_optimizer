"""The render core: escaping, determinism, the URL allow-list and accent handling."""

import hashlib
import io
from pathlib import Path

import pytest
from pypdf import PdfReader

from app.rendering.accent import validate_accent
from app.rendering.fetcher import AllowlistFetcher, FetchBlocked, is_allowed
from app.rendering.manifest import AccentSpec
from app.rendering.registry import load_registry
from tests.unit.rendering._render_helpers import persona, render, text_of

SPEC = AccentSpec(
    default="#1F3A5F", palette=["#1F3A5F", "#0F766E", "#7C2D12", "#4C1D95", "#111827"]
)


def test_accent_accepts_palette_colour_and_normalises_case() -> None:
    assert validate_accent("#0f766e", SPEC) == ("#0F766E", [])


@pytest.mark.parametrize(
    "bad", ["red;}body{display:none", "#12345", "#GGGGGG", "#FF0000", "", 7, ["#1F3A5F"]]
)
def test_accent_falls_back_with_warning(bad: object) -> None:
    assert validate_accent(bad, SPEC) == (SPEC.default, ["accent_invalid"])


def test_accent_none_is_the_default_without_warning() -> None:
    assert validate_accent(None, SPEC) == (SPEC.default, [])


def test_fetcher_allows_data_uri_and_template_files() -> None:
    font = Path("templates/fonts/Inter-400.ttf").resolve().as_uri()
    assert is_allowed("data:image/png;base64,AAAA") and is_allowed(font)


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "file:///C:/Windows/win.ini",
        "http://169.254.169.254/latest/meta-data/",
        "https://example.com/x.png",
        "ftp://example.com/a",
        "file:///" + str(Path("pyproject.toml").resolve()).replace("\\", "/"),
    ],
)
def test_fetcher_blocks_everything_else(url: str) -> None:
    assert not is_allowed(url)
    with pytest.raises(FetchBlocked):
        AllowlistFetcher().fetch(url)


def test_fetcher_blocks_parent_traversal_out_of_templates() -> None:
    url = (Path("templates/fonts").resolve() / ".." / ".." / "pyproject.toml").as_uri()
    assert not is_allowed(url)


HOSTILE = (
    "<script>x</script></div>{{ 7*7 }}{% raw %}<link rel=attachment href=file:///etc/passwd>"
    '<img src="http://evil.test/x.png">'
)


def test_hostile_text_is_rendered_literally() -> None:
    view = persona("tech-en")
    view["experience"][0]["bullets"][0] = HOSTILE
    view["summary"] = HOSTILE
    pdf = render("classic", view).pdf
    text = text_of(pdf)
    assert (
        "<script>x</script>" in text
        and "{{ 7*7 }}" in text
        and "49" not in text.split("7*7")[0][-3:]
    )
    reader = PdfReader(io.BytesIO(pdf))
    assert not reader.attachments
    assert b"evil.test" not in pdf


def test_html_in_name_cannot_break_out() -> None:
    view = persona("tech-en")
    view["name"] = '"><style>*{display:none}</style>'
    assert '"><style>*{display:none}</style>' in text_of(render("classic", view).pdf)


def test_same_input_gives_identical_bytes() -> None:
    view = persona("banker-en")
    a, b = render("classic", view).pdf, render("classic", view).pdf
    assert hashlib.sha256(a).hexdigest() == hashlib.sha256(b).hexdigest()


def test_different_accent_changes_the_output() -> None:
    m = load_registry().get("classic")
    other = next(c for c in m.accent.palette if c != m.accent.default)
    assert (
        render("classic", persona("banker-en")).pdf
        != render("classic", persona("banker-en"), accent=other).pdf
    )


def test_pdf_metadata_has_no_render_time() -> None:
    meta = PdfReader(io.BytesIO(render("classic", persona("banker-en")).pdf)).metadata
    assert meta is not None
    assert "2000" in str(meta.get("/CreationDate", "2000")) or meta.get("/CreationDate") is None


def test_bangla_titles_and_digits() -> None:
    text = text_of(render("classic", persona("govt-bn"), locale="bn").pdf)
    assert "সারসংক্ষেপ" in text  # the summary heading, in Bangla
    assert "\u09e7\u09e8" in text  # Bengali digits (১২) are used in a Bangla CV


def test_empty_section_is_not_rendered() -> None:
    view = persona("fresher-short")
    view["publications"] = []
    assert "Publications" not in text_of(render("classic", view).pdf)


def test_engine_log_is_empty_for_clean_input() -> None:
    assert render("classic", persona("tech-en")).engine_log == []


def test_cover_letter_escapes_text_and_loads_the_bangla_font() -> None:
    import io

    from pypdf import PdfReader

    from app.rendering.cover_letter_pdf import CoverLetterService

    cl = {
        "salutation": "Dear <b>Team</b>,",
        "opening_paragraph": "{{ 7*7 }} <script>x</script>",
        "body_paragraphs": ["আমি ঢাকায় থাকি।"],
        "closing_paragraph": "",
        "sign_off": "Regards",
    }
    pdf = CoverLetterService().render_to_pdf(cl, tone="formal", candidate_name="A", bangla=True)
    reader = PdfReader(io.BytesIO(pdf))
    text = "\n".join(p.extract_text() or "" for p in reader.pages)
    assert "<b>Team</b>" in text and "{{ 7*7 }}" in text
    fonts = {
        str(f.get("/BaseFont", ""))
        for p in reader.pages
        for f in p["/Resources"]["/Font"].values()
        for f in [f.get_object()]
    }
    assert any("HindSiliguri" in f for f in fonts)
