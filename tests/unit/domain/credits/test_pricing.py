"""Credit pricing: quotes, the price cap, template upgrades and pricing file validation."""

import pytest
import yaml

from app.config.credit_settings import PricingSettings
from app.config.settings import ConfigError
from app.domain.credits.errors import UnknownTier
from app.domain.credits.pricing import PriceQuote, PricingTable, quote, tier_rank, upgrade_charge

PRICING_FILE = PricingSettings().file


@pytest.fixture(scope="module")
def table() -> PricingTable:
    return PricingTable.from_file(PRICING_FILE)


@pytest.mark.parametrize(
    ("tier", "cover_letter", "deep", "total"),
    [
        ("standard", False, False, 8),
        ("standard", True, False, 13),
        ("standard", False, True, 11),
        ("standard", True, True, 16),
        ("designed", False, False, 10),
        ("designed", True, False, 15),
        ("designed", False, True, 13),
        ("designed", True, True, 18),
        ("premium", False, False, 12),
        ("premium", True, False, 17),
        ("premium", False, True, 15),
        ("premium", True, True, 20),
    ],
)
def test_quote(table, tier, cover_letter, deep, total):
    q = quote(table, tier, cover_letter=cover_letter, deep_tailoring=deep)
    tier_price = {"standard": 8, "designed": 10, "premium": 12}[tier]
    assert q == PriceQuote(
        total=total,
        tier=tier,
        tier_price=tier_price,
        cover_letter=5 if cover_letter else 0,
        deep_tailoring=3 if deep else 0,
    )


def test_quote_total_is_capped_at_max_price(table):
    capped = table.model_copy(update={"max_price": 14})
    q = quote(capped, "premium", cover_letter=True, deep_tailoring=True)
    assert (q.total, q.tier_price, q.cover_letter, q.deep_tailoring) == (14, 12, 5, 3)


def test_tier_rank_follows_file_order(table):
    assert [tier_rank(table, t) for t in ("standard", "designed", "premium")] == [0, 1, 2]


@pytest.mark.parametrize(
    ("paid", "new", "charge"),
    [
        ("standard", "premium", 4),
        ("premium", "designed", 0),
        ("designed", "premium", 2),
        ("designed", "designed", 0),
    ],
)
def test_upgrade_charge(table, paid, new, charge):
    assert upgrade_charge(table, paid, new) == charge


def test_unknown_tier(table):
    with pytest.raises(UnknownTier):
        quote(table, "gold", cover_letter=False, deep_tailoring=False)
    with pytest.raises(UnknownTier):
        tier_rank(table, "gold")
    with pytest.raises(UnknownTier):
        upgrade_charge(table, "gold", "premium")
    with pytest.raises(UnknownTier):
        upgrade_charge(table, "standard", "gold")


def _doc(**changes) -> str:
    doc = yaml.safe_load(PRICING_FILE.read_text(encoding="utf-8"))
    doc.update(changes)
    return yaml.safe_dump(doc, sort_keys=False)


@pytest.mark.parametrize(
    "text",
    [
        "tiers: [unclosed",
        "just a string",
        "",
        _doc(tiers={}),
        _doc(tiers={"standard": 8, "designed": 8, "premium": 12}),
        _doc(tiers={"standard": 10, "designed": 8, "premium": 12}),
        _doc(tiers={"standard": 0, "designed": 10, "premium": 12}),
        _doc(max_price=11),
        _doc(options={"cover_letter": -1, "deep_tailoring": 3}),
        _doc(options={"cover_letter": 5}),
        _doc(refunds={"analysis_fee": 2, "after_rewrite_refund_ratio": 0}),
        _doc(refunds={"analysis_fee": 2, "after_rewrite_refund_ratio": 1.5}),
        _doc(refunds={"analysis_fee": -1, "after_rewrite_refund_ratio": 0.5}),
        _doc(surprise=1),
    ],
)
def test_bad_pricing_file(tmp_path, text):
    path = tmp_path / "pricing.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError) as err:
        PricingTable.from_file(path)
    assert str(err.value) == "Invalid pricing file pricing.yaml"


@pytest.mark.parametrize("content", [None, b"\xff\xfe\x00"])
def test_unreadable_pricing_file(tmp_path, content):
    path = tmp_path / "pricing.yaml"
    if content is not None:
        path.write_bytes(content)
    with pytest.raises(ConfigError) as err:
        PricingTable.from_file(path)
    assert str(err.value) == "Invalid pricing file pricing.yaml"
