import hashlib
import logging
from dataclasses import dataclass, field

from pydantic import BaseModel

from app.adapters.db.errors import DbConflict
from app.container import Container
from app.domain.credits.pricing import DEFAULT_TIER
from app.domain.credits.refund_policy import Outcome, Progress
from app.pipeline.summary import ats_score_of
from app.ports.blob_storage import RENDERS_BUCKET, render_path
from app.ports.pipeline import JsonDict
from app.ports.repositories import COVER_LETTER_RENDER
from app.services.evidence import evidence_from, jd_fields, source_profile
from app.services.finalize_cv import CvRender, render_cv
from app.services.generation import DEEP_PASSES
from app.services.review import open_claims_at_finish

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
    undelivered: int = 0  # credits for paid parts that were not handed over
    error_code: str = "RENDER_FAILED"  # the job's, when status is failed


def prepare_finish(
    c: Container,
    thread_id: str,
    result: JsonDict,
    user_id: str,
    profile: JsonDict | None = None,
) -> SessionFinish | None:
    """Render and store the PDFs and say how a finished run's session ends, with the caller's
    user_id (never read from the row); None when it is not running.

    1. Renders the CV exactly as a preview would (Classic if the chosen template cannot), and
       the cover letter PDF if the run wrote one.
    2. Uploads them to the private renders bucket and records renders rows.
    3. Returns the row to write (current_render_id points at the CV render, with the tailored CV)
       and how to settle; a paid part that was not delivered is not charged. An
       ineligible run renders nothing, and one that leaves no stored CV PDF has failed.

    Writes no session status and settles nothing: `job_finish` commits the result, and only for
    the finisher that wins the job.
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
    post = jd_fields(result)

    # Check if eligible — only generate PDF if eligible
    if not result.get("eligible"):
        fields = {**post, "jd_domain": domain, "score_breakdown": scores}
        return SessionFinish("ineligible", "ineligible", "analysed", fields)

    live = profile or {}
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
    snapshot = source_profile(session, live)  # the look and the letter are as at Start
    chosen = session.options  # picked in the wizard, before the profile's own preference
    accent = session.accent or chosen.get("accent") or snapshot.get("accent_color")
    wants_bn = "bn" if snapshot.get("bangla_mode") else "en"
    locale = session.locale or chosen.get("locale") or wants_bn
    cv = (
        render_cv(c, user_id, thread_id, session, tailored, live, accent, locale)
        if tailored
        else CvRender(False, session.template_id or "classic")
    )
    if not cv.delivered:  # no CV to hand over: the run failed and costs nothing
        fields = {
            **post,
            "jd_domain": domain,
            "score_breakdown": scores,
            "tailored_cv": tailored,
        }
        return SessionFinish(
            "failed", "failed", "rewrite_started", fields, error_code=cv.error_code
        )

    # ── Cover letter PDF (optional) ─────────────────────────────────────────────
    cover_letter_text = None
    letter_delivered = False
    cl_result = result.get("cover_letter")
    if cl_result:
        try:
            candidate_name = snapshot.get("full_name", "")
            options = result.get("options")
            tone = (options.cover_letter_tone if options else None) or "formal"

            cl_service = c.make_cover_letter_renderer()
            cl_pdf_bytes = cl_service.render_to_pdf(
                cl_data=cl_result,
                tone=tone,
                candidate_name=candidate_name,
                bangla=bool(snapshot.get("bangla_mode", False)),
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

    # Paid parts that were not handed over go back to the user.
    undelivered = 0
    if session.options.get("cover_letter") and not letter_delivered:
        undelivered += c.pricing.options.cover_letter
    third_pass_ran = int(result.get("passes") or 0) >= DEEP_PASSES
    if session.options.get("deep_tailoring") and not third_pass_ran:
        undelivered += c.pricing.options.deep_tailoring
    if cv.fallback:
        paid = c.pricing.tiers[session.paid_tier or DEFAULT_TIER]
        undelivered += paid - c.pricing.tiers[DEFAULT_TIER]
    evidence = evidence_from(result)
    report = result.get("trust_report")
    open_claims = open_claims_at_finish(snapshot, tailored, report, evidence)
    fields = {
        **post,
        "jd_domain": domain,
        "template_id": cv.template_id,
        "score_after": ats_score,
        "score_breakdown": scores,
        "current_render_id": cv.render_id,
        "undelivered_credits": undelivered,
        "accent": cv.accent,
        "locale": cv.locale,
        "cover_letter_text": cover_letter_text,
        "tailored_cv": tailored,
        "ai_cv": tailored,  # kept as written; review decisions never change it
        "score_before": ats_score_of(result.get("ats_before")),
        "evidence": evidence.model_dump(mode="json") if evidence else None,
        "open_claims": open_claims,
        # The lock needs its reasons even when the run summary cannot be archived.
        "trust_report": report.model_dump(mode="json") if report else None,
    }
    if cv.fallback:
        fields["paid_tier"] = DEFAULT_TIER
        fields["extra_warnings"] = ["CLASSIC_FALLBACK"]
    return SessionFinish(
        "succeeded",
        "succeeded",
        "rewrite_started",
        fields,
        undelivered=undelivered,
    )
