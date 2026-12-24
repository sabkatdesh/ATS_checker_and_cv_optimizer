// The twelve real templates, as GET /templates returns them (names, tiers, prices, palettes).
import catalog from './templateCatalog.json' with { type: 'json' };

export const templates = catalog;

export const TIER_PRICE: Record<string, number> = { standard: 8, designed: 10, premium: 12 };
