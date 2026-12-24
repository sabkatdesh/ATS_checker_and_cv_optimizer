"""Registry loading, aliases and boot-time validation."""

from pathlib import Path

import pytest

from app.config.settings import ConfigError
from app.domain.credits.errors import UnknownTemplate
from app.rendering.registry import LEGACY_ALIASES, build_registry
from tests.unit.rendering._manifests import write_template


def three(root: Path) -> None:
    write_template(root, id="classic", sort_order=2)
    write_template(root, id="modern-minimal", sort_order=1)
    write_template(root, id="skills-first", sort_order=3, tier="designed", ats_safe=False)
    write_template(
        root,
        id="creative-portfolio",
        sort_order=4,
        tier="premium",
        ats_safe=False,
        photo="optional",
        photo_shape="circle",
        columns=2,
    )


def test_active_is_in_sort_order(tmp_path: Path) -> None:
    three(tmp_path)
    ids = [m.id for m in build_registry(tmp_path).active()]
    assert ids == ["modern-minimal", "classic", "skills-first", "creative-portfolio"]


def test_alias_resolves_legacy_ids(tmp_path: Path) -> None:
    three(tmp_path)
    reg = build_registry(tmp_path)
    assert reg.get("trades").id == "skills-first"
    assert reg.get("modern").id == "modern-minimal"
    assert reg.get("creative").id == "creative-portfolio"
    assert reg.has("trades") and not reg.has("nope")
    assert set(LEGACY_ALIASES) == {"modern", "trades", "creative"}


def test_unknown_template_raises(tmp_path: Path) -> None:
    three(tmp_path)
    with pytest.raises(UnknownTemplate):
        build_registry(tmp_path).get("nope")


def test_alias_to_missing_template_stops_boot(tmp_path: Path) -> None:
    write_template(tmp_path, id="classic")
    with pytest.raises(ConfigError):
        build_registry(tmp_path)  # default aliases point at templates that do not exist here


def test_invalid_manifest_names_only_the_folder(tmp_path: Path) -> None:
    folder = write_template(tmp_path, id="classic")
    (folder / "manifest.yaml").write_text("id: classic\nversion: 0\nSECRET: x\n", encoding="utf-8")
    with pytest.raises(ConfigError) as info:
        build_registry(tmp_path, aliases={})
    assert "classic" in str(info.value) and "SECRET" not in str(info.value)


def test_folder_name_must_match_id(tmp_path: Path) -> None:
    folder = write_template(tmp_path, id="classic")
    folder.rename(tmp_path / "other")
    with pytest.raises(ConfigError):
        build_registry(tmp_path, aliases={})


def test_missing_template_file_stops_boot(tmp_path: Path) -> None:
    folder = write_template(tmp_path, id="classic")
    (folder / "style.css").unlink()
    with pytest.raises(ConfigError):
        build_registry(tmp_path, aliases={})


def test_duplicate_sort_order_is_rejected(tmp_path: Path) -> None:
    write_template(tmp_path, id="classic", sort_order=1)
    write_template(tmp_path, id="compact", sort_order=1)
    with pytest.raises(ConfigError):
        build_registry(tmp_path, aliases={})


def test_folders_starting_with_underscore_are_ignored(tmp_path: Path) -> None:
    write_template(tmp_path, id="classic")
    (tmp_path / "_partials").mkdir()
    assert [m.id for m in build_registry(tmp_path, aliases={}).active()] == ["classic"]


def test_real_registry_loads_the_twelve_templates() -> None:
    from app.rendering.registry import load_registry

    active = load_registry().active()
    assert [m.id for m in active] == [
        "classic",
        "modern-minimal",
        "compact",
        "academic",
        "executive",
        "tech-sidebar",
        "skills-first",
        "clinical",
        "bd-corporate-photo",
        "creative-portfolio",
        "elegant",
        "bangla-first",
    ]
    tiers = [m.tier for m in active]
    assert tiers == ["standard"] * 4 + ["designed"] * 4 + ["premium"] * 4
    assert all(m.ats_safe for m in active[:4]) and not any(m.ats_safe for m in active[4:])
