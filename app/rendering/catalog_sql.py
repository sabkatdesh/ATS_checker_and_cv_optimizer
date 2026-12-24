"""SQL that mirrors the manifests into public.templates (generated, never hand-edited).

The migration file is produced by scripts/sync_templates_sql.py; a test fails when it drifts.
"""

import json

from app.rendering.manifest import TemplateManifest
from app.rendering.registry import LEGACY_ALIASES, TemplateRegistry

HEADER = (
    "-- Generated from templates/cv/*/manifest.yaml by scripts/sync_templates_sql.py.\n"
    "-- Do not edit by hand: change a manifest and regenerate. Safe to run twice.\n"
)

ALTER = """alter table public.templates
  add column if not exists name_bn text,
  add column if not exists photo_mode text not null default 'none'
    check (photo_mode in ('none', 'optional', 'required')),
  add column if not exists photo_shape text,
  add column if not exists max_pages int not null default 2 check (max_pages between 1 and 6),
  add column if not exists accent_default text,
  add column if not exists accent_palette text[],
  add column if not exists sort_order int;
"""

COLUMNS = (
    "id, version, name, name_bn, description, tier, ats_safe, columns, photo, photo_mode, "
    "photo_shape, max_pages, recommended_domains, accent_default, accent_palette, sort_order, "
    "manifest, is_active"
)
UPDATES = ", ".join(f"{c} = excluded.{c}" for c in COLUMNS.split(", ") if c != "id")


def _text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _array(values: list[str]) -> str:
    return "array[" + ", ".join(_text(v) for v in values) + "]::text[]"


def _row(m: TemplateManifest) -> str:
    manifest = json.dumps(m.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)
    shape = "null" if m.photo_shape is None else _text(m.photo_shape)
    parts = [
        _text(m.id),
        str(m.version),
        _text(m.name),
        _text(m.name_bn),
        _text(m.description),
        _text(m.tier),
        str(m.ats_safe).lower(),
        str(m.columns),
        str(m.photo != "none").lower(),
        _text(m.photo),
        shape,
        str(m.max_pages),
        _array(m.recommended_domains),
        _text(m.accent.default),
        _array(m.accent.palette),
        str(m.sort_order),
        _text(manifest) + "::jsonb",
        "true",
    ]
    return "  (" + ", ".join(parts) + ")"


def render_sql(registry: TemplateRegistry) -> str:
    rows = ",\n".join(_row(m) for m in registry.active())
    legacy = ", ".join(_text(i) for i in sorted(LEGACY_ALIASES))
    # A static migration generated from validated manifests, never run as a runtime query.
    return (
        f"{HEADER}\n{ALTER}\ninsert into public.templates ({COLUMNS})\nvalues\n{rows}\n"  # noqa: S608
        f"on conflict (id) do update set {UPDATES};\n\n"
        f"-- The original ids stay in the table (old sessions) but are no longer offered.\n"
        f"update public.templates set is_active = false where id in ({legacy});\n"
    )
