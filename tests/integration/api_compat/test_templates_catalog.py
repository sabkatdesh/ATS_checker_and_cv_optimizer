"""GET /templates serves the twelve templates with prices and thumbnail links."""

import pytest

from app.rendering.catalog import RegistryTemplateRepo
from app.rendering.registry import load_registry


@pytest.fixture
def catalog_backend(backend):
    backend.templates = RegistryTemplateRepo(load_registry())
    return backend


def test_templates_are_public_and_complete(catalog_backend, client) -> None:
    r = client.get("/templates")
    assert r.status_code == 200
    items = r.json()["templates"]
    assert len(items) == 12
    first = items[0]
    assert set(first) >= {
        "id",
        "name",
        "name_bn",
        "description",
        "tier",
        "price",
        "ats_safe",
        "columns",
        "photo_mode",
        "max_pages",
        "recommended_domains",
        "accent",
        "version",
        "thumbnail_url",
    }
    assert first["thumbnail_url"] == f"/templates/{first['id']}/thumbnail.webp?v={first['version']}"


def test_prices_follow_the_tier(catalog_backend, client) -> None:
    items = {t["id"]: t for t in client.get("/templates").json()["templates"]}
    assert items["classic"]["price"] == 8
    assert items["tech-sidebar"]["price"] == 10
    assert items["elegant"]["price"] == 12


def test_accent_palette_is_exposed(catalog_backend, client) -> None:
    accent = client.get("/templates").json()["templates"][0]["accent"]
    assert accent["default"] == accent["palette"][0] and 5 <= len(accent["palette"]) <= 6


def test_thumbnail_is_public_webp_with_long_cache(client) -> None:
    r = client.get("/templates/classic/thumbnail.webp")
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
    assert "immutable" in r.headers["cache-control"] and r.content[:4] == b"RIFF"


def test_thumbnail_follows_legacy_aliases_and_404s_unknown_ids(client) -> None:
    assert client.get("/templates/trades/thumbnail.webp").status_code == 200
    for bad in ("nope", "..%2F..%2Fpyproject.toml", "classic%2F..%2F..%2Fx"):
        assert client.get(f"/templates/{bad}/thumbnail.webp").status_code == 404


def test_thumbnail_url_from_the_listing_resolves(catalog_backend, client) -> None:
    first = client.get("/templates").json()["templates"][0]
    assert client.get(first["thumbnail_url"]).status_code == 200
