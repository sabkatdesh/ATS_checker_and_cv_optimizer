"""Which source entry or bullet each rewritten one came from. Pure and deterministic."""

from collections.abc import Callable
from difflib import SequenceMatcher
from typing import Any

from app.domain.trust.fuzzy import token_set_ratio
from app.domain.trust.normalise import normalise_text

ENTRY_MATCH = 90
ITEM_MATCH = 0.55
# a short bullet rewritten long: this share of its words is still there, and at least two of them
WORDS_KEPT = 0.6
_FILLER = frozenset("a an and the of to in on for with at by as".split())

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


def _words(text: str) -> frozenset[str]:
    """Words that carry meaning, with plural endings and punctuation left off."""
    words = (w.strip(".,;:!?()\"'").rstrip("s") for w in text.split())
    return frozenset(w for w in words if w and w not in _FILLER)


def _kept(source: frozenset[str], rewritten: frozenset[str]) -> float:
    shared = len(source & rewritten)
    return shared / len(source) if shared >= 2 else 0.0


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
    # the leftovers: a long rewrite looks nothing like its short source letter by letter
    _greedy(
        [
            (share, i, j)
            for i, a in enumerate(right)
            for j, s in enumerate(left)
            if (share := _kept(_words(s), _words(a))) >= WORDS_KEPT
        ],
        taken,
    )
    return taken
