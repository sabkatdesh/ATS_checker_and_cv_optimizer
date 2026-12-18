import hashlib
import logging
from dataclasses import dataclass, field

from pydantic import BaseModel

from app.adapters.db.errors import DbConflict
from app.container import Container
from app.domain.credits.refund_policy import Outcome, Progress
from app.pipeline.summary import ats_score_of
from app.ports.blob_storage import RENDERS_BUCKET, render_path
from app.ports.pipeline import JsonDict
from app.ports.repositories import COVER_LETTER_RENDER
from app.services.settlement import settle_session
from app.services.terminal import finish_session

logger = logging.getLogger(__name__)
PDF = "application/pdf"


def store_pdf(
    c: Container, user_id: str, thread_id: str, kind: str, data: bytes, template_id: str
) -> str:
    """Upload to the private bucket and record a renders row; returns the render id."""
    path = render_path(user_id, thread_id, "cv" if kind == "cv" else "cover_letter")
    c.storage.put(RENDERS_BUCKET, path, data, PDF)
    # Salted per session and kind: identical bytes in two sessions are two renders rows.
    digest = hashlib.sha256(f"{thread_id}:{kind}:".encode() + data).hexdigest()
    return c.renders.add(
        user_id, thread_id, pdf_path=path, content_hash=digest, template_id=template_id
    )


@dataclass(frozen=True)
class SessionFinish:
    """How a finished run ends its session: the row to write and how to settle it."""

    status: str  # succeeded | failed | ineligible
    outcome: Outcome
    progress: Progress
    fields: JsonDict = field(default_factory=dict)
    cover_letter_undelivered: bool = False


def finalize_session(
    c: Container,
    thread_id: str,
    result: JsonDict,
    user_id: str,
    profile: JsonDict | None = None,
) -> None:
    """
    Called after pipeline finishes, with the caller's user_id (never read from the row).
    1. Generates CV PDF (WeasyPrint via PDFGenerator)
    2. Optionally generates cover letter PDF (WeasyPrint via CoverLetterService)
    3. Uploads both PDFs to the private renders bucket and records renders rows
    4. Marks the session succeeded (current_render_id points at the CV render), stores the
       tailored CV and pipeline summary, deletes the thread's checkpoints, then settles the
       reservation; a paid cover letter that was not delivered is not charged. An ineligible
       run, or one that leaves no stored CV PDF, ends here too.

    Does nothing for a session that is no longer running (cancelled or failed meanwhile), and
    settles only after winning the status write.
    """
    finish = prepare_finish(c, thread_id, result, user_id, profile)
    if finish is not None:
        commit_finish(c, user_id, thread_id, finish)


def commit_finish(c: Container, user_id: str, thread_id: str, finish: SessionFinish) -> bool:
    """Write the terminal row (CAS on `running`), then settle; False when another writer won."""
    if not finish_session(
        c, user_id, thread_id, status=finish.status, awaiting_kind=None, **finish.fields
    ):
        return False
    settle_session(
        c,
        user_id,
        thread_id,
        finish.outcome,
        finish.progress,
        cover_letter_undelivered=finish.cover_letter_undelivered,
    )
    return True


def prepare_finish(
    c: Container,
    thread_id: str,
    result: JsonDict,
    user_id: str,
    profile: JsonDict | None = None,
) -> SessionFinish | None:
    """Render and store the PDFs and say how the session ends; None when it is not running.

    Writes no session status and settles nothing: the caller commits the result.
    """
    session = c.sessions.get(user_id, thread_id)
    if session is None or session.status != "running":
        logger.info("Not finalizing %s: the session is no longer running", thread_id)
        return None
    ats_score = ats_score_of(result.get("ats"))
    eligibility = result.get("eligibility")
    eligibility_score = eligibility.score if eligibility is not None else None
    domain = result.get("domain") or "general"
    scores = {"eligibility_score": eligibility_score}

    # Check if eligible — only generate PDF if eligible
    if not result.get("eligible"):
        fields = {"jd_domain": domain, "score_breakdown": scores}
        return SessionFinish("ineligible", "ineligible", "analysed", fields)

    profile = profile or {}
    # The template priced at start, not the profile's current preference.
    template_id = session.template_id or "classic"
    render_id = None
    cv_delivered = False
    structured_cv = result.get("tailored_cv")
    if not structured_cv:
        logger.info(
            "[PDF] No tailored_cv in pipeline result for %s. Result keys: %s",
            thread_id,
            list(result.keys()),
        )
    # Stored so another template can re-render this CV.
    tailored = (
        structured_cv.model_dump(mode="json")
        if isinstance(structured_cv, BaseModel)
        else structured_cv
    )
    if structured_cv:
        try:
            logger.info(
                "[PDF] Generating for %s, template=%s, domain=%s", thread_id, template_id, domain
            )
            pdf_bytes = c.make_pdf_renderer().render(
                cv_data=structured_cv,
                template_id=template_id,
                accent_color=profile.get("accent_color", "#4361ee"),
                bangla=bool(profile.get("bangla_mode", False)),
                domain=domain,
            )
            render_id = store_pdf(c, user_id, thread_id, "cv", pdf_bytes, template_id)
            cv_delivered = True
            logger.info("[PDF] Uploaded successfully for %s", thread_id)
        except DbConflict:
            cv_delivered = True
            logger.warning("[PDF] Render row conflict for %s; no PDF link recorded", thread_id)
        except Exception:
            logger.exception("[PDF] Generation failed for %s", thread_id)

    if not cv_delivered:  # no CV to hand over: the run failed and costs nothing
        fields = {"jd_domain": domain, "score_breakdown": scores, "tailored_cv": tailored}
        return SessionFinish("failed", "failed", "rewrite_started", fields)

    # ── Cover letter PDF (optional) ─────────────────────────────────────────────
    cover_letter_text = None
    letter_delivered = False
    cl_result = result.get("cover_letter")
    if cl_result:
        try:
            candidate_name = profile.get("full_name", "")
            options = result.get("options")
            tone = (options.cover_letter_tone if options else None) or "formal"

            cl_service = c.make_cover_letter_renderer()
            cl_pdf_bytes = cl_service.render_to_pdf(
                cl_data=cl_result,
                tone=tone,
                candidate_name=candidate_name,
                bangla=bool(profile.get("bangla_mode", False)),
            )
            # Plain text version — stored so frontend can show editable draft
            draft = cl_service.to_plain_text(cl_result, candidate_name)
            store_pdf(c, user_id, thread_id, "cover_letter", cl_pdf_bytes, COVER_LETTER_RENDER)
            cover_letter_text, letter_delivered = draft, True
        except DbConflict:
            cover_letter_text, letter_delivered = draft, True
            logger.warning("Cover letter render row conflict for %s", thread_id)
        except Exception:
            logger.exception("Cover letter PDF generation failed for %s", thread_id)

    letter_paid = bool(session.options.get("cover_letter"))
    fields = {
        "jd_domain": domain,
        "template_id": template_id,
        "score_after": ats_score,
        "score_breakdown": scores,
        "current_render_id": render_id,
        "cover_letter_text": cover_letter_text,
        "tailored_cv": tailored,
    }
    return SessionFinish(
        "succeeded",
        "succeeded",
        "rewrite_started",
        fields,
        cover_letter_undelivered=letter_paid and not letter_delivered,
    )
