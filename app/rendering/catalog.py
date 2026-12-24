"""The template catalogue served from the manifest registry (the TemplateRepo port).

The manifests are the source of truth for tiers and validity; the `templates` table is a mirror
kept for public reads and reporting (see supabase/migrations/20261224000000_templates_catalog.sql).
"""

from app.ports.repositories import JsonDict
from app.rendering.manifest import TemplateManifest
from app.rendering.registry import TemplateRegistry


def template_row(m: TemplateManifest) -> JsonDict:
    return {
        "id": m.id,
        "version": m.version,
        "name": m.name,
        "name_bn": m.name_bn,
        "description": m.description,
        "tier": m.tier,
        "ats_safe": m.ats_safe,
        "columns": m.columns,
        "photo": m.photo != "none",
        "photo_mode": m.photo,
        "photo_shape": m.photo_shape,
        "max_pages": m.max_pages,
        "recommended_domains": list(m.recommended_domains),
        "accent": {"default": m.accent.default, "palette": list(m.accent.palette)},
    }


class RegistryTemplateRepo:
    def __init__(self, registry: TemplateRegistry) -> None:
        self._registry = registry

    def list_active(self) -> list[JsonDict]:
        return [template_row(m) for m in self._registry.active()]

    def get_active(self, template_id: str) -> JsonDict | None:
        """None for an unknown template. A legacy id returns the row of its replacement."""
        if not self._registry.has(template_id):
            return None
        return template_row(self._registry.get(template_id))
