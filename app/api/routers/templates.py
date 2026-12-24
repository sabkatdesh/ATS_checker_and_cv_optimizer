from fastapi import APIRouter, Depends

from app.api.deps import get_container
from app.container import Container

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
