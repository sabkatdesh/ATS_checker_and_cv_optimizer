"""RegistryTemplateRepo: the TemplateRepo port served from the manifest registry."""

from app.rendering.catalog import RegistryTemplateRepo
from app.rendering.registry import load_registry


def repo() -> RegistryTemplateRepo:
    return RegistryTemplateRepo(load_registry())


def test_list_active_returns_the_twelve_in_catalogue_order() -> None:
    rows = repo().list_active()
    assert [r["id"] for r in rows][:2] == ["classic", "modern-minimal"]
    assert len(rows) == 12


def test_rows_carry_what_the_api_and_credits_need() -> None:
    row = repo().get_active("elegant")
    assert row is not None
    assert row["tier"] == "premium" and row["photo"] is True and row["photo_mode"] == "optional"
    assert row["photo_shape"] == "circle" and row["columns"] == 1 and row["max_pages"] == 2
    assert row["accent"]["default"] == row["accent"]["palette"][0]
    assert row["version"] >= 1 and row["name_bn"]


def test_legacy_ids_resolve_to_the_new_template() -> None:
    row = repo().get_active("trades")
    assert row is not None and row["id"] == "skills-first" and row["tier"] == "designed"


def test_unknown_id_is_none() -> None:
    assert repo().get_active("nope") is None
