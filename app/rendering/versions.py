"""Template version lock: a template's files may only change together with its version.

`templates/cv/versions.lock` records, per template, the version and a digest of its files, and
one digest for the shared files (partials, base css, fonts) tied to RENDERER_VERSION. The cache
key includes both versions, so a visual change without a bump would serve stale previews.
"""

import hashlib
import json
from pathlib import Path

from app.rendering.registry import FONTS_DIR, TEMPLATES_CV_DIR, load_registry

RENDERER_VERSION = "m8.4"  # bump when the engine, partials, base css or fonts change
LOCK_PATH = TEMPLATES_CV_DIR / "versions.lock"
_TEXT_SUFFIXES = {".html", ".css", ".yaml", ".yml", ".json", ".txt"}
_EXCLUDED = {"thumbnail.webp"}


def _digest(files: list[tuple[str, Path]]) -> str:
    h = hashlib.sha256()
    for rel, path in sorted(files):
        data = path.read_bytes()
        if path.suffix in _TEXT_SUFFIXES:
            data = data.replace(b"\r\n", b"\n")  # same digest on Windows and Linux
        h.update(rel.encode() + b"\0" + hashlib.sha256(data).digest())
    return h.hexdigest()


def _files_under(base: Path, label: str) -> list[tuple[str, Path]]:
    if base.is_file():
        return [(label, base)]
    if not base.is_dir():
        return []
    return [
        (f"{label}/{p.relative_to(base).as_posix()}", p)
        for p in base.rglob("*")
        if p.is_file() and p.name not in _EXCLUDED
    ]


def template_digest(folder: Path) -> str:
    return _digest(_files_under(folder, folder.name))


def shared_digest(root: Path = TEMPLATES_CV_DIR, fonts: Path = FONTS_DIR) -> str:
    files = _files_under(root / "_partials", "_partials")
    files += _files_under(root / "_base.css", "_base.css")
    files += _files_under(fonts, "fonts")
    return _digest(files)


def compute_lock(root: Path = TEMPLATES_CV_DIR, fonts: Path = FONTS_DIR) -> dict:
    registry = load_registry(root)
    return {
        "renderer_version": RENDERER_VERSION,
        "shared_sha256": shared_digest(root, fonts),
        "templates": {
            m.id: {"version": m.version, "sha256": template_digest(root / m.id)}
            for m in registry.active()
        },
    }


def read_lock(path: Path = LOCK_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def problems(current: dict, recorded: dict) -> list[str]:
    """Human-readable reasons why the committed lock no longer matches the files."""
    out: list[str] = []
    if current["renderer_version"] != recorded.get("renderer_version"):
        out.append("RENDERER_VERSION changed: run scripts/lock_template_versions.py")
    elif current["shared_sha256"] != recorded.get("shared_sha256"):
        out.append("shared files (partials, _base.css, fonts) changed: bump RENDERER_VERSION")
    rec = recorded.get("templates", {})
    for tid, cur in current["templates"].items():
        old = rec.get(tid)
        if old is None:
            out.append(f"{tid}: new template, run scripts/lock_template_versions.py")
        elif old["version"] != cur["version"]:
            out.append(f"{tid}: version changed, run scripts/lock_template_versions.py")
        elif old["sha256"] != cur["sha256"]:
            out.append(f"templates/cv/{tid} changed: bump version in manifest.yaml, then re-lock")
    out += [
        f"{tid}: removed template still in the lock"
        for tid in rec
        if tid not in current["templates"]
    ]
    return out
