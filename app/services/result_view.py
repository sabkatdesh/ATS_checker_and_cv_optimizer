"""The body of GET /sessions/{id}/result."""

from typing import Any

from app.domain.review.claims import open_hard
from app.domain.review.models import Line
from app.ports.repositories import JsonDict
from app.services.review import Reviewed, current_score


def _line(reviewed: Reviewed, line: Line) -> JsonDict:
    choice = reviewed.state.lines.get(line.id)
    decision = choice.decision if choice else "accepted"
    text = line.after
    if decision == "edited" and choice is not None:
        text = choice.text
    elif decision == "rejected":
        text = line.before
    elif decision == "removed":
        text = None
    return {**line.model_dump(), "decision": decision, "text": text}


def _sections(reviewed: Reviewed) -> list[JsonDict]:
    grouped: dict[str, dict[str, JsonDict]] = {}
    for line in reviewed.lines:
        entries = grouped.setdefault(line.section, {})
        entry = entries.setdefault(line.entry, {"label": line.label, "lines": []})
        entry["lines"].append(_line(reviewed, line))
    return [{"key": key, "entries": list(entries.values())} for key, entries in grouped.items()]


def _counts(reviewed: Reviewed) -> dict[str, int]:
    states = [x.state for x in reviewed.lines]
    decisions = [d.decision for d in reviewed.state.lines.values()]
    return {
        **{name: states.count(name) for name in ("changed", "added", "removed")},
        **{name: decisions.count(name) for name in ("rejected", "edited")},
    }


def _score(reviewed: Reviewed) -> JsonDict:
    session = reviewed.session
    ats = reviewed.evidence.ats if reviewed.evidence else None
    match = current_score(reviewed)
    breakdown = match.breakdown if match else {}
    return {
        "applies": match is not None,
        "before": session.score_before,
        "after": ats.score if ats else session.score_after,
        "current": match.score if match else session.score_after,
        "breakdown": {name: part.model_dump() for name, part in breakdown.items()},
        "missing": [word for part in breakdown.values() for word in part.missing],
    }


def _trust(reviewed: Reviewed) -> JsonDict:
    report = reviewed.report
    return {
        "status": report.status if report else None,
        "open_hard": open_hard(reviewed.claims),
        "claims": [claim.model_dump() for claim in reviewed.claims],
        "checked": report.sources.model_dump() if report else {"cv": 0, "answers": 0},
        "unusual_instructions": bool(report and report.injection_warnings),
    }


def result_view(reviewed: Reviewed) -> dict[str, Any]:
    session = reviewed.session
    summary = session.pipeline_summary or {}
    text = session.cover_letter_text
    return {
        "session_id": session.id,
        "rev": session.review_rev,
        "title": session.jd_title,
        "company": session.jd_company,
        "template_id": session.template_id,
        "paid_tier": session.paid_tier,
        "accent": session.accent,
        "locale": session.locale,
        "profile_as_of": session.created_at.isoformat() if session.created_at else None,
        "score": _score(reviewed),
        "sections": _sections(reviewed),
        "counts": _counts(reviewed),
        "trust": _trust(reviewed),
        "warnings": list(summary.get("warnings") or []),
        "can_download": open_hard(reviewed.claims) == 0
        and (reviewed.report is not None or not reviewed.session.open_claims),
        "letter": {"text": text, "has_pdf": bool(session.cover_letter_pdf_path)} if text else None,
    }
