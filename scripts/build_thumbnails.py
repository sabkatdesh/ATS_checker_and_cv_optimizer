"""Build the gallery thumbnail of every template from a fixture CV.

  uv run python scripts/build_thumbnails.py            # rebuild all
  uv run python scripts/build_thumbnails.py --only elegant
  uv run python scripts/build_thumbnails.py --check    # exit 1 if one is missing or stale

Writes templates/cv/<id>/thumbnail.webp (page 1, 360 px wide) and templates/cv/thumbnails.json
(the template version each thumbnail was built from).
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.rendering import raster  # noqa: E402
from app.rendering.engine import RenderInput, render_pdf  # noqa: E402
from app.rendering.manifest import TemplateManifest  # noqa: E402
from app.rendering.photo import photo_data_uri, process_photo  # noqa: E402
from app.rendering.registry import TEMPLATES_CV_DIR, load_registry  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "cv_view"
PHOTO = ROOT / "tests" / "fixtures" / "photos" / "a.png"
PERSONAS = {
    "tech": "tech-en",
    "finance": "banker-en",
    "legal": "banker-en",
    "general": "banker-en",
    "medical": "nurse-mixed",
    "education": "academic-long",
    "trades": "tech-en",
    "creative": "tech-en",
}


def persona_for(m: TemplateManifest) -> str:
    return PERSONAS.get(m.recommended_domains[0], "tech-en")


def build(m: TemplateManifest) -> bytes:
    view = json.loads((FIXTURES / f"{persona_for(m)}.json").read_text(encoding="utf-8"))
    photo = photo_data_uri(process_photo(PHOTO.read_bytes()).webp) if m.photo != "none" else None
    result = render_pdf(RenderInput(m, view, view["locale"], m.accent.default, photo))
    return raster.rasterise(result.pdf, raster.THUMB_WIDTH)[0]


def write_stamp(root: Path, versions: dict[str, int]) -> None:
    (root / "thumbnails.json").write_text(
        json.dumps(versions, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )


def stale(
    manifests: list[TemplateManifest], stamped: dict[str, int], present: set[str]
) -> list[str]:
    """Ids whose thumbnail is missing or was built from an older template version."""
    return [m.id for m in manifests if m.id not in present or stamped.get(m.id) != m.version]


def main(argv: list[str]) -> int:
    manifests = list(load_registry().active())
    stamp_file = TEMPLATES_CV_DIR / "thumbnails.json"
    stamped = json.loads(stamp_file.read_text(encoding="utf-8")) if stamp_file.exists() else {}
    if "--check" in argv:
        present = {m.id for m in manifests if (TEMPLATES_CV_DIR / m.id / "thumbnail.webp").exists()}
        bad = stale(manifests, stamped, present)
        if bad:
            print("stale or missing thumbnails:", ", ".join(bad))
        return 1 if bad else 0
    only = argv[argv.index("--only") + 1] if "--only" in argv else None
    for m in manifests:
        if only and m.id != only:
            continue
        (TEMPLATES_CV_DIR / m.id / "thumbnail.webp").write_bytes(build(m))
        stamped[m.id] = m.version
        print("built", m.id)
    write_stamp(TEMPLATES_CV_DIR, stamped)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
