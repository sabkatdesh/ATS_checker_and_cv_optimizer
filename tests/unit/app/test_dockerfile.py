"""The image rules, checked as text so they hold without Docker."""

import re
from pathlib import Path

DOCKERFILE = Path("Dockerfile").read_text(encoding="utf-8")
IGNORE = Path(".dockerignore").read_text(encoding="utf-8").split()


def test_every_base_image_is_pinned_by_digest() -> None:
    bases = re.findall(r"^FROM (\S+)", DOCKERFILE, re.M)
    assert len(bases) == 2
    assert all(re.search(r"@sha256:[0-9a-f]{64}$", base) for base in bases)


def test_dependencies_come_from_the_lock_without_dev_tools() -> None:
    assert "uv sync --locked --no-dev" in DOCKERFILE


def test_runs_as_a_plain_user_and_refuses_an_unset_env() -> None:
    assert "USER 10001" in DOCKERFILE
    assert "ENV=must-be-set" in DOCKERFILE
    assert "OBS__RELEASE=$GIT_SHA" in DOCKERFILE


def test_has_the_libraries_weasyprint_needs() -> None:
    for package in ("libpango-1.0-0", "libpangoft2-1.0-0", "libharfbuzz-subset0", "fontconfig"):
        assert package in DOCKERFILE


def test_only_named_paths_enter_the_build() -> None:
    assert IGNORE[0] == "*"
    allowed = {line[1:] for line in IGNORE if line.startswith("!")}
    assert allowed == {"app", "templates", "scripts/check_ledger.py", "pyproject.toml", "uv.lock"}
    assert not re.search(r"^COPY \. ", DOCKERFILE, re.M)
