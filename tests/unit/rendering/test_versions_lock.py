"""The version lock: template files and versions change together."""

from pathlib import Path

import pytest

from app.rendering import versions
from app.rendering.registry import build_registry
from app.rendering.versions import compute_lock, problems, template_digest
from tests.unit.rendering._manifests import write_template


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    write_template(tmp_path, id="classic")
    (tmp_path / "_partials").mkdir()
    (tmp_path / "_partials" / "a.html").write_text("a\n", encoding="utf-8")
    (tmp_path / "_base.css").write_text("x{}\n", encoding="utf-8")
    fonts = tmp_path / "fonts"
    fonts.mkdir()
    (fonts / "F.ttf").write_bytes(b"\x00font")
    monkeypatch.setattr(versions, "load_registry", lambda r: build_registry(r, aliases={}))
    return tmp_path


def lock_of(root: Path) -> dict:
    return compute_lock(root, root / "fonts")


def test_unchanged_files_have_no_problems(root: Path) -> None:
    assert problems(lock_of(root), lock_of(root)) == []


def test_editing_a_template_without_a_bump_is_reported(root: Path) -> None:
    recorded = lock_of(root)
    (root / "classic" / "style.css").write_text("body{color:red}\n", encoding="utf-8")
    msgs = problems(lock_of(root), recorded)
    assert len(msgs) == 1 and "bump version" in msgs[0] and "classic" in msgs[0]


def test_a_version_bump_asks_for_a_relock_only(root: Path) -> None:
    recorded = lock_of(root)
    write_template(root, id="classic", version=2)
    (root / "classic" / "style.css").write_text("body{color:red}\n", encoding="utf-8")
    msgs = problems(lock_of(root), recorded)
    assert msgs == ["classic: version changed, run scripts/lock_template_versions.py"]


def test_changing_a_shared_file_requires_a_renderer_bump(root: Path) -> None:
    recorded = lock_of(root)
    (root / "_partials" / "a.html").write_text("changed\n", encoding="utf-8")
    assert "bump RENDERER_VERSION" in problems(lock_of(root), recorded)[0]
    (root / "fonts" / "F.ttf").write_bytes(b"\x00other")
    assert problems(lock_of(root), recorded)


def test_thumbnail_is_not_part_of_the_digest(root: Path) -> None:
    before = template_digest(root / "classic")
    (root / "classic" / "thumbnail.webp").write_bytes(b"RIFF")
    assert template_digest(root / "classic") == before


def test_line_endings_do_not_change_the_digest(root: Path) -> None:
    before = template_digest(root / "classic")
    css = root / "classic" / "style.css"
    lf = css.read_bytes().replace(b"\r\n", b"\n")
    css.write_bytes(lf.replace(b"\n", b"\r\n"))
    assert b"\r\n" in css.read_bytes()
    assert template_digest(root / "classic") == before


def test_committed_lock_matches_the_repository() -> None:
    """Fails when templates/cv/<id>/ or the shared files changed without a bump and a re-lock."""
    recorded = versions.read_lock()
    current = versions.compute_lock()
    assert problems(current, recorded) == [], "run scripts/lock_template_versions.py after bumping"
