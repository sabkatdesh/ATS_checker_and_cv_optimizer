"""Every reviewable line, with where its value lives on each side."""

import hashlib
from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum
from typing import Any

from app.domain.cv.rewrite import RewrittenCV
from app.domain.cv.universal_cv import UniversalCVStructured
from app.domain.review.models import Line, LineState
from app.domain.review.pairing import ENTRY_SECTIONS, entry_name, pair_entries, pair_items

SET_FIELDS = ("tools_used", "technologies")  # compared as sets, never paired by likeness
# (rewritten entry, source entry, rewritten item, source item)
Where = tuple[int | None, int | None, int | None, int | None]
REQUIRED = ("job_title", "name", "title", "qualification", "setting", "organization", "language")


@dataclass(frozen=True)
class Slot:
    line: Line
    ai_entry: int | None = None
    src_entry: int | None = None
    ai_item: int | None = None
    src_item: int | None = None
    src_field: str = ""  # the skills list a removed skill came from


def _id(side: str, section: str, entry: int | None, field: str, item: int | None) -> str:
    key = f"{side}|{section}|{entry}|{field}|{item}"
    return hashlib.sha1(key.encode(), usedforsecurity=False).hexdigest()[:12]


def _text(value: Any) -> str | None:
    if isinstance(value, Enum):
        value = value.value
    return None if value is None or value == "" else str(value)


def _state(before: str | None, after: str | None) -> LineState:
    if before is None:
        return "added"
    if after is None:
        return "removed"
    return "unchanged" if before.split() == after.split() else "changed"


def _line(
    section: str,
    field: str,
    before: str | None,
    after: str | None,
    *,
    entry: str = "",
    label: str = "",
    where: Where = (None, None, None, None),
    editable: bool = True,
    src_field: str = "",
) -> Slot:
    ai_entry, src_entry, ai_item, src_item = where
    if after is None:  # the value only exists on the source side
        line_id = _id("s", section, src_entry, src_field or field, src_item)
    else:
        line_id = _id("a", section, ai_entry, field, ai_item)
    line = Line(
        id=line_id,
        section=section,
        entry=entry,
        label=label,
        field=field,
        before=before,
        after=after,
        state=_state(before, after),
        editable=editable,
    )
    return Slot(line, ai_entry, src_entry, ai_item, src_item, src_field)


def _skills(source: UniversalCVStructured, ai: RewrittenCV) -> Iterator[Slot]:
    """One set across all the skill lists: moving a skill between lists is not a change."""
    fields = list(type(ai.skills).model_fields)
    known = {s.strip().casefold(): s for f in fields for s in getattr(source.skills, f)}
    kept: set[str] = set()
    for field in fields:
        for i, skill in enumerate(getattr(ai.skills, field)):
            key = skill.strip().casefold()
            kept.add(key)
            before = skill if key in known else None
            yield _line("skills", field, before, skill, where=(None, None, i, None))
    for field in fields:
        for i, skill in enumerate(getattr(source.skills, field)):
            key = skill.strip().casefold()
            if key not in kept:
                kept.add(key)
                where = (None, None, None, i)
                yield _line("skills", field, skill, None, where=where, src_field=field)


def _list_field(
    section: str, field: str, src: list[str], out: list[str], a: int, s: int, label: str
) -> Iterator[Slot]:
    if field in SET_FIELDS:
        keys = {v.strip().casefold(): j for j, v in enumerate(src)}
        pairs = {
            i: keys[v.strip().casefold()] for i, v in enumerate(out) if v.strip().casefold() in keys
        }
    else:
        pairs = pair_items(src, out)
    group = f"a{a}"
    for i, value in enumerate(out):
        j = pairs.get(i)
        before = None if j is None else (value if field in SET_FIELDS else src[j])
        where: Where = (a, s, i, j)
        yield _line(section, field, before, value, entry=group, label=label, where=where)
    for j, value in enumerate(src):
        if j not in pairs.values():
            where = (a, s, None, j)
            yield _line(section, field, value, None, entry=group, label=label, where=where)


def _label(section: str, entry: Any) -> str:
    org, title = entry_name(section, entry)
    return f"{title} at {org}" if org and title else title or org


def _section(section: str, src: list[Any], out: list[Any]) -> Iterator[Slot]:
    pairs = pair_entries(section, src, out)
    for a, new in enumerate(out):
        s = pairs.get(a)
        label = _label(section, new)
        where: Where = (a, s, None, None)
        if s is None:
            yield _line(
                section,
                "entry",
                None,
                label,
                entry=f"a{a}",
                label=label,
                where=where,
                editable=False,
            )
            continue
        old = src[s]
        for field in type(new).model_fields:
            before, after = getattr(old, field), getattr(new, field)
            if isinstance(before, list) or isinstance(after, list):
                yield from _list_field(section, field, before or [], after or [], a, s, label)
                continue
            if _text(before) is None and _text(after) is None:
                continue
            editable = all(v is None or type(v) is str for v in (before, after))
            yield _line(
                section,
                field,
                _text(before),
                _text(after),
                entry=f"a{a}",
                label=label,
                where=where,
                editable=editable,
            )
    for s, old in enumerate(src):
        if s not in pairs.values():
            label = _label(section, old)
            gone: Where = (None, s, None, None)
            yield _line(
                section,
                "entry",
                label,
                None,
                entry=f"s{s}",
                label=label,
                where=gone,
                editable=False,
            )


def build_slots(source: UniversalCVStructured, ai: RewrittenCV) -> list[Slot]:
    """Contact details are not listed: they belong to the profile."""
    slots: list[Slot] = []
    before, after = source.professional_summary or None, ai.professional_summary or None
    if before or after:
        slots.append(_line("professional_summary", "professional_summary", before, after))
    slots += _skills(source, ai)
    for section in ENTRY_SECTIONS:
        slots += _section(section, getattr(source, section), getattr(ai, section))
    return slots
