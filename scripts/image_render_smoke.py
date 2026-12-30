"""Runs inside the built image: render a Latin and a Bangla CV from mounted fixtures."""

import json
import sys
from pathlib import Path

sys.path.insert(0, "/srv")

from app.rendering.registry import load_registry  # noqa: E402
from app.rendering.render_job import RenderJobInput, run_render_job  # noqa: E402


def main(folder: str) -> int:
    accent = load_registry().get("classic").accent.palette[0]
    for name, locale in (("tech-en", "en"), ("govt-bn", "bn")):
        view = json.loads((Path(folder) / f"{name}.json").read_text(encoding="utf-8"))
        out = run_render_job(RenderJobInput("classic", view, locale, accent, None, False))
        if not out.pdf or not out.pdf.startswith(b"%PDF"):
            raise SystemExit(f"{name}: no PDF")
        print(f"{name}: {out.page_count} page(s), {out.render_ms} ms")  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
