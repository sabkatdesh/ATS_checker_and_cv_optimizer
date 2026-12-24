"""Which source entry or bullet each rewritten one came from. Pure and deterministic."""

from collections.abc import Callable
from difflib import SequenceMatcher
from typing import Any

from app.domain.trust.fuzzy import token_set_ratio
from app.domain.trust.normalise import normalise_text

ENTRY_MATCH = 90
ITEM_MATCH = 0.55

# section -> (organisation field, title field)
ENTRY_SECTIONS: dict[str, tuple[str | None, str]] = {
    "work_experience": ("company_name", "job_title"),
    "education": ("institution", "degree"),
    "certifications": ("issuer", "name"),
    "projects": (None, "title"),
    "publications": ("journal_or_venue", "title"),
    "licenses": ("issuing_body", "name"),
    "clinical_practice": ("institution", "setting"),
    "trade_qualifications": ("certifying_body", "qualification"),
    "languages": (None, "language"),
    "volunteering": ("organization", "role"),
    "awards": ("issuer", "title"),
}
_DATE_FIELDS = ("start_date", "end_date", "graduation_year", "year")


def entry_name(section: str, entry: Any) -> tuple[str, str]:
    """(organisation, title), "" where the entry has none."""
    org, title = ENTRY_SECTIONS[section]
    return str(getattr(entry, org) or "") if org else "", str(getattr(entry, title) or "")


def _dates(entry: Any) -> tuple[Any, ...]:
    return tuple(getattr(entry, f, None) for f in _DATE_FIELDS)


def _greedy(scored: list[tuple[float, int, int]], taken: dict[int, int]) -> None:
    """Best score first; each side is used once. Ties go to the earlier positions."""
    used = set(taken.values())
    for _, ai, src in sorted(scored, key=lambda s: (-s[0], s[1], s[2])):
        if ai not in taken and src not in used:
            taken[ai] = src
            used.add(src)


def pair_entries(section: str, source: list[Any], rewritten: list[Any]) -> dict[int, int]:
    """Rewritten index -> source index: by name, then equal dates, then the organisation alone,
    so a changed degree or title still shows as a change that can be undone."""

    def name_score(a: Any, s: Any) -> float:
        return token_set_ratio(" ".join(entry_name(section, a)), " ".join(entry_name(section, s)))

    def same_dates(a: Any, s: Any) -> float:
        return float(_dates(a) == _dates(s) and any(_dates(a)))

    def organisation(a: Any, s: Any) -> float:
        return token_set_ratio(entry_name(section, a)[0], entry_name(section, s)[0])

    rules: list[tuple[Callable[[Any, Any], float], float]] = [
        (name_score, ENTRY_MATCH),
        (same_dates, 1),
        (organisation, ENTRY_MATCH),
    ]
    taken: dict[int, int] = {}
    for score, floor in rules:
        _greedy(
            [
                (value, i, j)
                for i, a in enumerate(rewritten)
                for j, s in enumerate(source)
                if (value := score(a, s)) >= floor
            ],
            taken,
        )
    return taken


def pair_items(source: list[str], rewritten: list[str]) -> dict[int, int]:
    """Rewritten bullet index -> source bullet index, exact matches first."""
    left = [normalise_text(s) for s in source]
    right = [normalise_text(a) for a in rewritten]
    scored = [
        (ratio, i, j)
        for i, a in enumerate(right)
        for j, s in enumerate(left)
        if (ratio := 2.0 if rewritten[i] == source[j] else SequenceMatcher(None, s, a).ratio())
        >= ITEM_MATCH
    ]
    taken: dict[int, int] = {}
    _greedy(scored, taken)
    return taken
