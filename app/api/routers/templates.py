from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from app.api.deps import get_container
from app.container import Container
from app.rendering.registry import TEMPLATES_CV_DIR, load_registry

router = APIRouter()


@router.get("/templates")
def list_templates(c: Container = Depends(get_container)):
    """The twelve CV templates with their credit price (public, no auth required)."""
    prices = c.pricing.tiers
    items = []
    for row in c.templates.list_active():
        extra: dict[str, object] = {}
        if "tier" in row and row["tier"] in prices:
            extra["price"] = prices[row["tier"]]
        if "version" in row:
            extra["thumbnail_url"] = f"/templates/{row['id']}/thumbnail.webp?v={row['version']}"
        items.append({**row, **extra})
    return {"templates": items}


@router.get("/templates/{template_id}/thumbnail.webp")
def template_thumbnail(template_id: str) -> FileResponse:
    """The gallery thumbnail (public). The id is checked against the registry, never used as a
    path directly; `?v=<version>` in the listing makes the long cache safe."""
    registry = load_registry()
    if not registry.has(template_id):
        raise HTTPException(status_code=404, detail="Template not found")
    path = TEMPLATES_CV_DIR / registry.get(template_id).id / "thumbnail.webp"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Thumbnail not found")
    return FileResponse(
        path,
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=86400, immutable"},
    )
