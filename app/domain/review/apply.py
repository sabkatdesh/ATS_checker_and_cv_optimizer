"""Rebuild the current CV from the source, the model's rewrite and the decisions. The inputs are
never changed, so any decision can be undone. No decision means accepted."""

from collections import defaultdict
from typing import Any

from app.domain.cv.rewrite import RewrittenCV
from app.domain.cv.universal_cv import UniversalCVStructured
from app.domain.review.models import LineDecision, ReviewState
from app.domain.review.slots import REQUIRED, Slot, build_slots

_DROP = object()


class _Changes:
    def __init__(self) -> None:
        self.items: dict[tuple[str, int | None, str], dict[int, Any]] = defaultdict(dict)
        self.appends: dict[tuple[str, int | None, str], list[Any]] = defaultdict(list)
        self.scalars: dict[tuple[str, int | None, str], Any] = {}
        self.dropped: dict[str, set[int]] = defaultdict(set)
        self.restored: dict[str, list[int]] = defaultdict(list)


def _value(slot: Slot, choice: LineDecision, src: dict[str, Any]) -> Any:
    """What the line now holds: a value, _DROP, or None meaning "leave it as written"."""
    line = slot.line
    if choice.decision == "removed":
        return _DROP
    if choice.decision == "edited":
        return choice.text if line.editable else None
    if line.state == "added":
        return _DROP
    if line.state == "unchanged":
        return None
    if slot.src_item is not None:
        return line.before
    if line.section == "professional_summary":
        return line.before
    return src[line.section][slot.src_entry][line.field]  # dates and years keep their type


def _collect(slot: Slot, choice: LineDecision, src: dict[str, Any], out: _Changes) -> None:
    line, section = slot.line, slot.line.section
    if line.field == "entry":
        if line.state == "added" and choice.decision in ("rejected", "removed"):
            out.dropped[section].add(slot.ai_entry)  # type: ignore[arg-type]
        elif line.state == "removed" and choice.decision in ("rejected", "edited"):
            out.restored[section].append(slot.src_entry)  # type: ignore[arg-type]
        return
    value = _value(slot, choice, src)
    if value is None:
        return
    key = (section, slot.ai_entry, line.field)
    is_item = slot.ai_item is not None or slot.src_item is not None
    if is_item and line.state == "removed":
        if value is not _DROP:
            out.appends[key].append(value)
    elif is_item:
        out.items[key][slot.ai_item] = value  # type: ignore[index]
    elif value is _DROP and line.field in REQUIRED and slot.ai_entry is not None:
        out.dropped[section].add(slot.ai_entry)  # an entry cannot lose its name
    else:
        out.scalars[key] = None if value is _DROP else value


def apply_review(
    source: UniversalCVStructured, ai: RewrittenCV, review: ReviewState
) -> RewrittenCV:
    data, src = ai.model_dump(), source.model_dump()
    out = _Changes()
    for slot in build_slots(source, ai):
        choice = review.lines.get(slot.line.id)
        if choice is not None and choice.decision != "accepted":
            _collect(slot, choice, src, out)

    def holder(section: str, entry: int | None) -> dict[str, Any]:
        if section == "professional_summary":
            return data
        return data[section] if entry is None else data[section][entry]

    for (section, entry, field), value in out.scalars.items():
        holder(section, entry)[field] = value
    for key in {*out.items, *out.appends}:
        section, entry, field = key
        target = holder(section, entry)
        changed = out.items.get(key, {})
        kept = [changed.get(i, v) for i, v in enumerate(target[field])]
        target[field] = [v for v in kept if v is not _DROP] + out.appends.get(key, [])
    for section in {*out.dropped, *out.restored}:
        gone = out.dropped.get(section, set())
        kept = [e for i, e in enumerate(data[section]) if i not in gone]
        data[section] = kept + [src[section][i] for i in out.restored.get(section, [])]
    return RewrittenCV.model_validate(data)
