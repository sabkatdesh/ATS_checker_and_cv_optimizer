"""The line by line view of a rewrite, with the model's stated reason where it has one."""

from app.domain.cv.rewrite import TEXT_LIMIT, RewrittenCV
from app.domain.cv.universal_cv import UniversalCVStructured
from app.domain.review.models import Line
from app.domain.review.slots import build_slots


def _reason(line: Line, ai: RewrittenCV) -> str | None:
    if line.state == "unchanged":
        return None
    for note in ai.change_log:
        if note.section != line.section:
            continue
        for said, shown in ((note.after, line.after), (note.before, line.before)):
            if said and shown and shown[:TEXT_LIMIT] == said:
                return note.reason
    return None


def build_lines(source: UniversalCVStructured, ai: RewrittenCV) -> list[Line]:
    slots = build_slots(source, ai)
    return [s.line.model_copy(update={"reason": _reason(s.line, ai)}) for s in slots]
