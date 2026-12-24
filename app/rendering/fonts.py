"""Glyph coverage of the bundled fonts, and clean-up of text the fonts cannot show."""

from dataclasses import dataclass
from functools import cache
from typing import Any

from fontTools.ttLib import TTFont

from app.rendering.registry import FONTS_DIR

# Pictographs and symbols: stripped (they print as empty boxes and carry no CV content).
_EMOJI_RANGES = (
    (0x2190, 0x21FF),  # arrows (the plain → used in text is covered and never reaches here)
    (0x2300, 0x23FF),
    (0x2600, 0x27BF),
    (0x2B00, 0x2BFF),
    (0x1F000, 0x1FAFF),
    (0xFE00, 0xFE0F),  # variation selectors
)
_IGNORED = {0x200B, 0x2060, 0xFEFF}  # zero-width characters the engine drops on its own


@cache
def font_coverage() -> frozenset[int]:
    """Every code point that at least one bundled font can draw."""
    covered: set[int] = set()
    for path in sorted(FONTS_DIR.glob("*.ttf")):
        covered |= set(TTFont(path, lazy=True).getBestCmap())
    return frozenset(covered)


def _is_emoji(cp: int) -> bool:
    return any(lo <= cp <= hi for lo, hi in _EMOJI_RANGES)


@dataclass(frozen=True)
class CoverageReport:
    emoji: frozenset[str]
    missing: frozenset[str]


def check_text_coverage(text: str) -> CoverageReport:
    cov = font_coverage()
    emoji: set[str] = set()
    missing: set[str] = set()
    for ch in text:
        cp = ord(ch)
        if cp in cov or ch.isspace() or cp in _IGNORED or cp < 0x20:
            continue
        (emoji if _is_emoji(cp) else missing).add(ch)
    return CoverageReport(frozenset(emoji), frozenset(missing))


def _walk(value: Any, counts: dict[str, int]) -> Any:
    if isinstance(value, str):
        cov = font_coverage()
        out = []
        for ch in value:
            cp = ord(ch)
            if cp in cov or ch.isspace() or cp in _IGNORED or cp < 0x20:
                out.append(ch)
            elif _is_emoji(cp):
                counts["emoji"] += 1
            else:
                counts["missing"] += 1
                out.append(ch)  # keep the user's text; the renderer shows a box and we warn
        return "".join(out)
    if isinstance(value, dict):
        return {k: _walk(v, counts) for k, v in value.items()}
    if isinstance(value, list):
        return [_walk(v, counts) for v in value]
    return value


def strip_unsupported(data: Any) -> tuple[Any, list[str]]:
    """A copy of `data` without emoji, plus warnings such as ["emoji_stripped:3"]."""
    counts = {"emoji": 0, "missing": 0}
    clean = _walk(data, counts)
    warnings = []
    if counts["emoji"]:
        warnings.append(f"emoji_stripped:{counts['emoji']}")
    if counts["missing"]:
        warnings.append(f"glyph_missing:{counts['missing']}")
    return clean, warnings
