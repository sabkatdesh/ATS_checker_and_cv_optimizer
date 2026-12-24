"""Loads and validates every template manifest at boot (a bad manifest stops the app)."""

from functools import cache
from pathlib import Path

import yaml
from pydantic import ValidationError

from app.config.settings import ConfigError
from app.domain.credits.errors import UnknownTemplate
from app.rendering.manifest import TemplateManifest

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATES_CV_DIR = REPO_ROOT / "templates" / "cv"
FONTS_DIR = REPO_ROOT / "templates" / "fonts"
REQUIRED_FILES = ("template.html", "style.css")

# Ids used by the six original templates; old sessions and saved choices keep working.
LEGACY_ALIASES: dict[str, str] = {
    "modern": "modern-minimal",
    "trades": "skills-first",
    "creative": "creative-portfolio",
}


class TemplateRegistry:
    def __init__(self, manifests: list[TemplateManifest], aliases: dict[str, str]) -> None:
        self._by_id = {m.id: m for m in manifests}
        self._ordered = sorted(manifests, key=lambda m: m.sort_order)
        self._aliases = aliases
        for old, new in aliases.items():
            if new not in self._by_id:
                raise ConfigError(f"Alias {old} points at a missing template")

    def resolve_alias(self, template_id: str) -> str:
        return self._aliases.get(template_id, template_id)

    def has(self, template_id: str) -> bool:
        return self.resolve_alias(template_id) in self._by_id

    def get(self, template_id: str) -> TemplateManifest:
        try:
            return self._by_id[self.resolve_alias(template_id)]
        except KeyError:
            raise UnknownTemplate(template_id) from None

    def active(self) -> list[TemplateManifest]:
        return list(self._ordered)


def _load_one(folder: Path) -> TemplateManifest:
    try:
        raw = yaml.safe_load((folder / "manifest.yaml").read_text(encoding="utf-8"))
        manifest = TemplateManifest.model_validate(raw)
    except (OSError, ValueError, yaml.YAMLError, ValidationError):
        raise ConfigError(f"Invalid manifest in templates/cv/{folder.name}") from None
    if manifest.id != folder.name:
        raise ConfigError(f"Manifest id does not match folder templates/cv/{folder.name}")
    for name in REQUIRED_FILES:
        if not (folder / name).is_file():
            raise ConfigError(f"templates/cv/{folder.name} is missing {name}")
    return manifest


def build_registry(root: Path, aliases: dict[str, str] | None = None) -> TemplateRegistry:
    folders = sorted(p for p in root.iterdir() if p.is_dir() and (p / "manifest.yaml").exists())
    manifests = [_load_one(f) for f in folders]
    orders = [m.sort_order for m in manifests]
    if len(set(orders)) != len(orders):
        raise ConfigError("Template sort_order values must be unique")
    return TemplateRegistry(manifests, LEGACY_ALIASES if aliases is None else aliases)


@cache
def load_registry(root: Path = TEMPLATES_CV_DIR) -> TemplateRegistry:
    """Cached for the life of the process. Raises ConfigError naming the bad template only."""
    return build_registry(root)
