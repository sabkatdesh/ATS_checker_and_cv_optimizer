"""Rewrite the visual baselines. Linux only (WSL Ubuntu or CI); see docs/visual-baselines.md.

  uv run python scripts/update_visual_baselines.py [--only TEMPLATE_ID]

Review the changed PNGs in `git diff --stat` / an image viewer, then commit them together with
the template version bump that caused them.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.rendering import versions  # noqa: E402
from app.rendering.registry import load_registry  # noqa: E402
from tests.visual._cases import baseline_path, cases, render_pages  # noqa: E402


def main(argv: list[str]) -> int:
    if sys.platform != "linux":
        print("Baselines are rendered on Linux only (WSL Ubuntu or CI). Refusing to run.")
        return 1
    problems = versions.problems(versions.compute_lock(), versions.read_lock())
    if problems:
        print("versions.lock is stale: bump versions and run scripts/lock_template_versions.py")
        return 1
    only = argv[argv.index("--only") + 1] if "--only" in argv else None
    registry = load_registry()
    for template_id, persona in cases():
        if only and template_id != only:
            continue
        pages = render_pages(registry.get(template_id), persona)
        for stale in baseline_path(template_id, persona, 1).parent.glob(f"{persona}-p*.png"):
            stale.unlink()
        for number, page in enumerate(pages, start=1):
            path = baseline_path(template_id, persona, number)
            path.parent.mkdir(parents=True, exist_ok=True)
            page.save(path, optimize=True)
        print("wrote", template_id, persona, len(pages), "page(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
