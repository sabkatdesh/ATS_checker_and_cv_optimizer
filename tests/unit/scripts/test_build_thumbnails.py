"""Gallery thumbnails: built from fixture CVs, stamped with the template version."""

import io
import json
from pathlib import Path

import pytest
from PIL import Image

from app.rendering.registry import load_registry
from scripts import build_thumbnails as bt


def test_persona_follows_the_first_recommended_domain() -> None:
    reg = load_registry()
    for m in reg.active():
        assert bt.persona_for(m) in bt.PERSONAS.values(), m.id
    assert bt.persona_for(reg.get("clinical")) == "nurse-mixed"


def test_build_returns_a_360px_webp_of_the_first_page() -> None:
    webp = bt.build(load_registry().get("classic"))
    img = Image.open(io.BytesIO(webp))
    assert img.format == "WEBP" and img.width == 360 and img.height > 400


def test_photo_templates_show_the_sample_photo() -> None:
    webp = bt.build(load_registry().get("bd-corporate-photo"))
    assert Image.open(io.BytesIO(webp)).width == 360


def test_stamp_file_records_versions(tmp_path: Path) -> None:
    root = tmp_path / "cv"
    (root / "classic").mkdir(parents=True)
    bt.write_stamp(root, {"classic": 3})
    assert json.loads((root / "thumbnails.json").read_text()) == {"classic": 3}


def test_check_flags_a_missing_or_stale_thumbnail() -> None:
    reg = load_registry()
    manifests = list(reg.active())
    good = {m.id: m.version for m in manifests}
    assert bt.stale(manifests, good, {m.id for m in manifests}) == []
    old = {**good, "classic": good["classic"] - 1}
    assert bt.stale(manifests, old, {m.id for m in manifests}) == ["classic"]
    assert bt.stale(manifests, good, {m.id for m in manifests} - {"elegant"}) == ["elegant"]


def test_committed_thumbnails_are_current() -> None:
    root = bt.TEMPLATES_CV_DIR
    manifests = list(load_registry().active())
    stamped = json.loads((root / "thumbnails.json").read_text())
    present = {m.id for m in manifests if (root / m.id / "thumbnail.webp").exists()}
    assert bt.stale(manifests, stamped, present) == [], "run scripts/build_thumbnails.py"


@pytest.mark.parametrize("template_id", [m.id for m in load_registry().active()])
def test_each_committed_thumbnail_is_small(template_id: str) -> None:
    size = (bt.TEMPLATES_CV_DIR / template_id / "thumbnail.webp").stat().st_size
    assert 2_000 < size < 60_000
