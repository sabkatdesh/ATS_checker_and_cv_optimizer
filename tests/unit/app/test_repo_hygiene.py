"""Repo hygiene: files the build needs must not be hidden by .gitignore, and the remote
test gate must name the live dev project."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _gitignore_lines() -> list[str]:
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    return [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]


def test_gitignore_build_rule_is_rooted() -> None:
    lines = _gitignore_lines()
    assert "build/" not in lines  # a bare rule also hides frontend/build/csp.ts
    assert "/build/" in lines


def test_frontend_build_files_exist() -> None:
    assert (ROOT / "frontend" / "build" / "csp.ts").is_file()
    assert (ROOT / "frontend" / "build" / "csp.test.ts").is_file()


def test_remote_gate_names_the_live_dev_project() -> None:
    from tests.remote import _gate

    assert _gate.DEV_PROJECT_REF == "gtjxwtrjcslpilrufyzv"
