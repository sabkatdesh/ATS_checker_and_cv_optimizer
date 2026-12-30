"""Legacy API shape of a cv_sessions row (the frontend reads these field names).

Mapping from the v2 columns:
  thread_id              <- id (UUIDv7 text; also the LangGraph thread_id)
  status                 <- legacy_status(status, awaiting_kind)
  job_description        <- jd_text
  ats_score              <- score_after
  semantic_score         <- score_breakdown.semantic_score (not produced yet: null)
  improvement_score      <- score_breakdown.improvement_score (not produced yet: null)
  eligibility_score      <- score_breakdown.eligibility_score
  gaps                   <- score_breakdown.gaps (question texts while awaiting answers)
  pdf_url                <- signed URL for renders.pdf_path of current_render_id
  template_id            <- template_id
  domain                 <- jd_domain
  cover_letter_requested <- options.cover_letter
  cover_letter_tone      <- options.cover_letter_tone
  cover_letter_length    <- options.cover_letter_length
  cover_letter_text      <- cover_letter_text
  cover_letter_pdf_url   <- signed URL for the session's 'cover_letter' renders row
  created_at             <- created_at (ISO 8601)
  job_id (/status only)  <- the session's generate job, null for a session without one
  paid_tier (/status)    <- paid_tier (standard | designed | premium)
"""

from typing import Any

from app.container import Container
from app.domain.sessions.status import legacy_status
from app.ports.jobs import JobRow
from app.ports.repositories import JsonDict, SessionRow
from app.services.job_settle import handover_status
from app.services.letter_review import open_letter_claims
from app.services.pdf_links import signed_pdf_url
from app.services.refunds import settled_refund

_MAX_EVENTS = 500


def _scores(row: SessionRow) -> JsonDict:
    return dict(row.score_breakdown or {})


def list_view(c: Container, user_id: str, row: SessionRow) -> JsonDict:
    """The /sessions list fields (the legacy list column set)."""
    scores = _scores(row)
    return {
        "thread_id": row.id,
        "status": legacy_status(row.status, row.awaiting_kind),
        "job_description": row.jd_text,
        "ats_score": row.score_after,
        "semantic_score": scores.get("semantic_score"),
        "improvement_score": scores.get("improvement_score"),
        "eligibility_score": scores.get("eligibility_score"),
        # no link while a hard claim is undecided
        "pdf_url": None if row.open_claims else signed_pdf_url(c, user_id, row.pdf_path),
        "template_id": row.template_id,
        "domain": row.jd_domain,
        "cover_letter_requested": bool(row.options.get("cover_letter")),
        "cover_letter_text": row.cover_letter_text,
        # Set by status_view only: the list lacks what a letter is checked against.
        "cover_letter_pdf_url": None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "title": row.jd_title,
        "company": row.jd_company,
        "open_claims": row.open_claims,
        "thumbnail_url": signed_pdf_url(c, user_id, row.thumbnail_path),
    }


def _reloaded(c: Container, row: SessionRow, job: JobRow | None) -> JsonDict:
    """What a reloaded page cannot get from the live stream it missed."""
    refund = settled_refund(c, job) if job is not None else None
    asked: JsonDict = {}
    expires_at = None
    if job is not None and row.status == "awaiting_input":
        expires_at = job.expires_at.isoformat() if job.expires_at else None
        if row.awaiting_kind == "questions":
            events = c.job_events.after(job.id, 0, _MAX_EVENTS)
            asked = next((e.payload for e in reversed(events) if e.type == "question"), {})
    return {
        "letter_job": _letter_job(c, row),
        "questions": list(asked.get("questions") or []),
        "expires_at": asked.get("expires_at") or expires_at,
        "title": row.jd_title,
        "company": row.jd_company,
        "refund": refund.model_dump() if refund is not None else None,
        "warnings": list((row.pipeline_summary or {}).get("warnings") or []),
        "open_claims": row.open_claims,
    }


def _letter_job(c: Container, row: SessionRow) -> JsonDict | None:
    """The newest letter order of a finished CV, with what it cost once it has ended."""
    if row.status != "succeeded":
        return None
    job = c.jobs.letter_for_session(row.user_id, row.id)
    if job is None:
        return None
    refund = settled_refund(c, job)
    return {
        "id": job.id,
        "status": handover_status(c, job, row.cover_letter_text is not None),
        "refund": refund.model_dump() if refund is not None else None,
    }


def _letter_url(c: Container, user_id: str, row: SessionRow) -> str | None:
    """No link while a statement in the letter is undecided."""
    if not row.cover_letter_pdf_path or open_letter_claims(c, user_id, row):
        return None
    return signed_pdf_url(c, user_id, row.cover_letter_pdf_path)


def status_view(c: Container, user_id: str, row: SessionRow) -> JsonDict:
    """The /status fields: the list fields plus the HITL and option fields, and the job, so a
    reloaded page can follow and stop the run."""
    job = c.jobs.for_session(user_id, row.id)
    extra: dict[str, Any] = {
        "user_id": row.user_id,
        "job_id": job.id if job is not None else None,
        "gaps": list(_scores(row).get("gaps") or []),
        "paid_tier": row.paid_tier,  # what the user has paid for: a switch up to it is free
        "cover_letter_tone": row.options.get("cover_letter_tone"),
        "cover_letter_length": row.options.get("cover_letter_length"),
        "cover_letter_pdf_url": _letter_url(c, user_id, row),
        **_reloaded(c, row, job),
    }
    return {**list_view(c, user_id, row), **extra}
