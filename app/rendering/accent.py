"""Accent colour validation: the only user-chosen value that reaches the stylesheet."""

import re

from app.rendering.manifest import AccentSpec

_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def validate_accent(value: object, spec: AccentSpec) -> tuple[str, list[str]]:
    """(colour to use, warnings). Anything not a #RRGGBB from the template's palette falls back."""
    if isinstance(value, str):
        candidate = value.strip()
        if _HEX.match(candidate) and candidate.upper() in spec.palette:
            return candidate.upper(), []
        return spec.default, ["accent_invalid"]
    if value is None:
        return spec.default, []
    return spec.default, ["accent_invalid"]
