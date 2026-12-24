"""Builders for manifest dicts and template folders used by the rendering tests."""

from pathlib import Path
from typing import Any

import yaml

from app.rendering.manifest import ALL_SECTIONS


def make(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "classic",
        "version": 1,
        "sort_order": 1,
        "name": "Classic",
        "name_bn": "ক্লাসিক",
        "description": "Serif headings and rule lines.",
        "tier": "standard",
        "ats_safe": True,
        "columns": 1,
        "photo": "none",
        "photo_shape": None,
        "max_pages": 2,
        "recommended_domains": ["finance"],
        "section_order": list(ALL_SECTIONS),
        "sidebar_sections": [],
        "fonts": {"latin": "SourceSerif", "bengali": "NotoSerifBengali"},
        "accent": {
            "default": "#1F3A5F",
            "palette": ["#1F3A5F", "#14532D", "#7A1F2B", "#3F3F46", "#1E40AF", "#5B2A86"],
        },
        "compact_steps": [{"font_scale": 0.96, "spacing_scale": 0.9}],
        "supports_bangla": True,
    }
    base.update(over)
    return base


def write_template(root: Path, **over: Any) -> Path:
    """Create root/<id>/ with manifest.yaml, template.html and style.css; returns the folder."""
    data = make(**over)
    folder = root / data["id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.yaml").write_text(
        yaml.safe_dump(data, allow_unicode=True), encoding="utf-8"
    )
    (folder / "template.html").write_text("<html></html>\n", encoding="utf-8")
    (folder / "style.css").write_text("body{}\n", encoding="utf-8")
    return folder
