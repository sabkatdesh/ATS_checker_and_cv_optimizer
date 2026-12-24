"""Template manifest rules (doc 04 section 3)."""

import pytest
from pydantic import ValidationError

from app.rendering.manifest import ALL_SECTIONS, TemplateManifest, contrast_on_white
from tests.unit.rendering._manifests import make


def test_valid_manifest_loads() -> None:
    m = TemplateManifest.model_validate(make())
    assert m.id == "classic" and m.accent.default == "#1F3A5F"


def test_accent_is_normalised_to_upper_case() -> None:
    acc = {"default": "#1f3a5f", "palette": ["#1f3a5f", "#14532d", "#7a1f2b", "#3f3f46", "#1e40af"]}
    m = TemplateManifest.model_validate(make(accent=acc))
    assert m.accent.default == "#1F3A5F"


def test_rejects_bad_accent_default() -> None:
    acc = {"default": "#12345", "palette": ["#1F3A5F"] * 5}
    with pytest.raises(ValidationError):
        TemplateManifest.model_validate(make(accent=acc))


def test_rejects_default_outside_palette() -> None:
    acc = {"default": "#000000", "palette": ["#1F3A5F", "#14532D", "#7A1F2B", "#3F3F46", "#1E40AF"]}
    with pytest.raises(ValidationError):
        TemplateManifest.model_validate(make(accent=acc))


def test_rejects_low_contrast_palette_colour() -> None:
    palette = ["#1F3A5F", "#14532D", "#7A1F2B", "#3F3F46", "#F5E000"]  # yellow on white
    with pytest.raises(ValidationError):
        TemplateManifest.model_validate(make(accent={"default": "#1F3A5F", "palette": palette}))


def test_palette_needs_five_or_six_colours() -> None:
    with pytest.raises(ValidationError):
        TemplateManifest.model_validate(
            make(accent={"default": "#1F3A5F", "palette": ["#1F3A5F", "#14532D"]})
        )


def test_photo_shape_required_when_photo_is_set() -> None:
    with pytest.raises(ValidationError):
        TemplateManifest.model_validate(
            make(photo="optional", photo_shape=None, ats_safe=False, tier="premium")
        )
    ok = make(photo="optional", photo_shape="circle", ats_safe=False, tier="premium")
    assert TemplateManifest.model_validate(ok).photo_shape == "circle"


def test_photo_shape_must_be_empty_without_photo() -> None:
    with pytest.raises(ValidationError):
        TemplateManifest.model_validate(make(photo="none", photo_shape="circle"))


def test_ats_safe_needs_one_column_and_no_photo() -> None:
    with pytest.raises(ValidationError):
        TemplateManifest.model_validate(make(ats_safe=True, columns=2))
    with pytest.raises(ValidationError):
        TemplateManifest.model_validate(make(ats_safe=True, photo="optional", photo_shape="circle"))


def test_compact_steps_must_not_grow() -> None:
    steps = [{"font_scale": 0.92, "spacing_scale": 0.8}, {"font_scale": 0.96, "spacing_scale": 0.9}]
    with pytest.raises(ValidationError):
        TemplateManifest.model_validate(make(compact_steps=steps))


def test_compact_step_scales_are_bounded() -> None:
    with pytest.raises(ValidationError):
        TemplateManifest.model_validate(
            make(compact_steps=[{"font_scale": 0.5, "spacing_scale": 0.9}])
        )


def test_every_section_must_have_a_home() -> None:
    order = [s for s in ALL_SECTIONS if s != "awards"]
    with pytest.raises(ValidationError):
        TemplateManifest.model_validate(make(section_order=order))


def test_sidebar_sections_count_as_placed() -> None:
    order = [s for s in ALL_SECTIONS if s != "skills"]
    m = TemplateManifest.model_validate(
        make(
            section_order=order,
            sidebar_sections=["skills"],
            columns=2,
            ats_safe=False,
            tier="designed",
        )
    )
    assert m.sidebar_sections == ["skills"]


def test_rejects_unknown_fields_and_bad_ids() -> None:
    with pytest.raises(ValidationError):
        TemplateManifest.model_validate(make(surprise=1))
    with pytest.raises(ValidationError):
        TemplateManifest.model_validate(make(id="Bad Id"))


def test_contrast_helper_matches_known_values() -> None:
    assert contrast_on_white("#000000") == pytest.approx(21.0, rel=1e-3)
    assert contrast_on_white("#FFFFFF") == pytest.approx(1.0, rel=1e-3)
