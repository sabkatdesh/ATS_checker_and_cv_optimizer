"""Font coverage: every character a CV can plausibly contain must have a bundled glyph."""

import json
import unicodedata
from pathlib import Path

from app.rendering.fonts import check_text_coverage, font_coverage, strip_unsupported

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "cv_view"


def test_bengali_block_is_fully_covered() -> None:
    cov = font_coverage()
    assigned = [c for c in range(0x0980, 0x09FF) if unicodedata.name(chr(c), None)]
    missing = [hex(c) for c in assigned if c not in cov]
    assert missing == []
    for c in (0x200C, 0x200D, 0x0964, 0x0965, 0x09F3):  # ZWNJ, ZWJ, danda, double danda, taka
        assert c in cov, hex(c)


def test_latin_and_common_punctuation_are_covered() -> None:
    cov = font_coverage()
    text = (
        "".join(chr(c) for c in range(0x20, 0x7F))
        + "".join(chr(c) for c in range(0xA0, 0x100))
        + "\u2013\u2014\u2018\u2019\u201c\u201d\u2022\u00b7\u20ac\u20b9\u2026\u2192\u00d7"
    )
    assert [c for c in text if ord(c) not in cov] == []


def test_every_fixture_character_is_covered() -> None:
    cov = font_coverage()
    for path in sorted(FIXTURES.glob("*.json")):
        text = path.read_text(encoding="utf-8")
        missing = sorted({c for c in json.loads(text) and text if c.strip() and ord(c) not in cov})
        assert missing == [], f"{path.name}: {missing}"


def test_emoji_is_reported_separately_from_missing_glyphs() -> None:
    report = check_text_coverage("Sales \U0001f680 lead \u4e2d")
    assert report.emoji == frozenset({"\U0001f680"})
    assert report.missing == frozenset({"\u4e2d"})


def test_plain_text_has_no_findings() -> None:
    report = check_text_coverage("ক্ষ Python \u2013 ঢাকা")
    assert not report.emoji and not report.missing


def test_strip_unsupported_removes_emoji_and_warns_once_per_kind() -> None:
    cv = {
        "name": "Ana \U0001f680",
        "items": ["ok", "x\U0001f525y", {"deep": "\u2705 done"}],
        "n": 3,
    }
    clean, warnings = strip_unsupported(cv)
    assert clean == {"name": "Ana ", "items": ["ok", "xy", {"deep": " done"}], "n": 3}
    assert warnings == ["emoji_stripped:3"]


def test_strip_unsupported_keeps_other_missing_text_but_warns() -> None:
    clean, warnings = strip_unsupported({"a": "中文"})
    assert clean == {"a": "中文"} and warnings == ["glyph_missing:2"]


def test_strip_unsupported_does_not_mutate_its_input() -> None:
    cv = {"a": ["\U0001f680"]}
    strip_unsupported(cv)
    assert cv == {"a": ["\U0001f680"]}
