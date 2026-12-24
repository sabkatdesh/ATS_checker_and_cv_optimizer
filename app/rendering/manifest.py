"""Template manifest: the validated description of one CV template (doc 04 section 3)."""

import re
from typing import Literal, Self, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.domain.cv.domain_enum import Domain

SectionKey = Literal[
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
]
ALL_SECTIONS: tuple[str, ...] = get_args(SectionKey)

Tier = Literal["standard", "designed", "premium"]
PhotoMode = Literal["none", "optional", "required"]
PhotoShape = Literal["square", "portrait_4_5", "circle"]

ACCENT_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
MIN_CONTRAST = 4.5  # text on white, WCAG AA
_STRICT = ConfigDict(frozen=True, extra="forbid")


def contrast_on_white(hex_colour: str) -> float:
    """WCAG contrast ratio of a #RRGGBB colour against white."""
    channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    luminance = 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    return 1.05 / (luminance + 0.05)


class AccentSpec(BaseModel):
    model_config = _STRICT

    default: str
    palette: list[str] = Field(min_length=5, max_length=6)

    @field_validator("default")
    @classmethod
    def _hex_default(cls, v: str) -> str:
        if not ACCENT_RE.match(v):
            raise ValueError("accent must be #RRGGBB")
        return v.upper()

    @field_validator("palette")
    @classmethod
    def _hex_palette(cls, colours: list[str]) -> list[str]:
        out = []
        for c in colours:
            if not ACCENT_RE.match(c):
                raise ValueError("palette colours must be #RRGGBB")
            if contrast_on_white(c) < MIN_CONTRAST:
                raise ValueError("palette colour below 4.5:1 contrast on white")
            out.append(c.upper())
        if len(set(out)) != len(out):
            raise ValueError("palette colours must be unique")
        return out

    @model_validator(mode="after")
    def _default_in_palette(self) -> Self:
        if self.default not in self.palette:
            raise ValueError("default accent must be one of the palette colours")
        return self


class CompactStep(BaseModel):
    model_config = _STRICT

    font_scale: float = Field(ge=0.8, le=1.0)
    spacing_scale: float = Field(ge=0.7, le=1.0)


class TemplateManifest(BaseModel):
    model_config = _STRICT

    id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,40}$")
    version: int = Field(ge=1)
    sort_order: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=60)
    name_bn: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1, max_length=200)
    tier: Tier
    ats_safe: bool
    columns: Literal[1, 2]
    photo: PhotoMode
    photo_shape: PhotoShape | None
    max_pages: int = Field(ge=1, le=6)
    recommended_domains: list[str]
    section_order: list[SectionKey]
    sidebar_sections: list[SectionKey] = Field(default_factory=list)
    fonts: dict[str, str]
    accent: AccentSpec
    compact_steps: list[CompactStep] = Field(max_length=3)
    supports_bangla: bool
    bilingual_headings: bool = False
    title_overrides: dict[str, dict[str, str]] = Field(default_factory=dict)

    @field_validator("recommended_domains")
    @classmethod
    def _known_domains(cls, domains: list[str]) -> list[str]:
        known = {d.value for d in Domain}
        if not domains or any(d not in known for d in domains):
            raise ValueError("recommended_domains must be known domains")
        return domains

    @model_validator(mode="after")
    def _cross_checks(self) -> Self:
        if (self.photo == "none") != (self.photo_shape is None):
            raise ValueError("photo_shape is required exactly when photo is not none")
        if self.ats_safe and (self.columns != 1 or self.photo != "none"):
            raise ValueError("ATS-safe templates are single column without a photo")
        steps = self.compact_steps
        for a, b in zip(steps, steps[1:], strict=False):
            if b.font_scale > a.font_scale or b.spacing_scale > a.spacing_scale:
                raise ValueError("compact steps must not grow")
        placed = [*self.section_order, *self.sidebar_sections]
        if len(set(placed)) != len(placed):
            raise ValueError("a section is placed twice")
        missing = [s for s in ALL_SECTIONS if s not in placed]
        if missing:
            raise ValueError(f"sections without a place: {missing}")
        return self
