"""The content key of a render: the same inputs always give the same key."""

import hashlib
import json
from typing import Any

from app.rendering.manifest import TemplateManifest
from app.rendering.versions import RENDERER_VERSION


def render_key(
    *,
    user_id: str,
    session_id: str,
    manifest: TemplateManifest,
    cv: dict[str, Any],
    accent: str,
    photo_sha256: str | None,
    locale: str,
    watermark: bool,
    extras: dict[str, Any] | None = None,
) -> str:
    """sha256 over the canonical JSON of everything that changes the output.

    The user and session are inside the key, so a cached object always sits under its owner's
    storage prefix and `delete_prefix(user_id)` erases every cached render of an account."""
    payload = {
        "user_id": user_id,
        "session_id": session_id,
        "template_id": manifest.id,
        "template_version": manifest.version,
        "cv": cv,
        "extras": extras or {},
        "accent": accent,
        "photo_sha256": photo_sha256,
        "locale": locale,
        "renderer_version": RENDERER_VERSION,
        "watermark": watermark,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
