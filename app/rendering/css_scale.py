"""Compact steps: scale a stylesheet's type and spacing without touching the page geometry."""

import re

_FONT_PROPS = re.compile(r"\b(font-size|letter-spacing)\s*:\s*([^;}]+)")
_SPACE_PROPS = re.compile(
    r"\b(margin(?:-[a-z]+)?|padding(?:-[a-z]+)?|(?:row-|column-)?gap)\s*:\s*([^;}]+)"
)
_LENGTH = re.compile(r"(-?\d*\.?\d+)(pt|mm)\b")


def _scale_values(match: re.Match[str], factor: float) -> str:
    def one(m: re.Match[str]) -> str:
        if m[1].startswith("-"):  # negative offsets bleed into the page margin: keep them exact
            return m[0]
        return f"{round(float(m[1]) * factor, 3):g}{m[2]}"

    value = _LENGTH.sub(one, match[2])
    return f"{match[1]}: {value}"


def _split_blocks(css: str) -> list[tuple[bool, str]]:
    """(is_page_rule, text) chunks; @page blocks (with nested margin boxes) are kept intact."""
    chunks: list[tuple[bool, str]] = []
    i = 0
    while i < len(css):
        j = css.find("@page", i)
        if j < 0:
            chunks.append((False, css[i:]))
            break
        chunks.append((False, css[i:j]))
        depth, k = 0, css.index("{", j)
        while k < len(css):
            depth += css[k] == "{"
            depth -= css[k] == "}"
            k += 1
            if depth == 0:
                break
        chunks.append((True, css[j:k]))
        i = k
    return chunks


def scale_css(css: str, font_scale: float, spacing_scale: float) -> str:
    """Multiply font sizes and letter spacing by font_scale, and margins, padding and gaps by
    spacing_scale. `@page` rules are left alone so the sidebars and bands keep their geometry."""
    out = []
    for is_page, text in _split_blocks(css):
        if not is_page:
            text = _FONT_PROPS.sub(lambda m: _scale_values(m, font_scale), text)
            text = _SPACE_PROPS.sub(lambda m: _scale_values(m, spacing_scale), text)
        out.append(text)
    return "".join(out)
