"""Handing a finished letter to its session. Only the finisher that won the job calls this."""

from typing import Any

import structlog

from app.adapters.db.errors import DbConflict
from app.container import Container
from app.domain.credits.refund_policy import Outcome
from app.domain.jobs.events import RefundData
from app.ports.jobs import JobRow
from app.ports.repositories import COVER_LETTER_RENDER, JsonDict
from app.services.evidence import source_profile
from app.services.finalize import store_pdf
from app.services.job_settle import settle_letter

_log = structlog.get_logger("jobs")


def finish_letter(
    c: Container, job: JobRow, outcome: Outcome, fields: dict[str, Any]
) -> tuple[RefundData | None, bool]:
    """(refund, delivered). A letter that cannot be handed over is not charged. The session's
    status stays as the CV left it."""
    delivered = True
    if outcome == "succeeded":
        try:
            _deliver(c, job, fields)
        except Exception as exc:
            _log.error("job.letter_not_delivered", job_id=job.id, error_type=type(exc).__name__)
            delivered, outcome = False, "failed"
    return settle_letter(c, job, outcome), delivered


def _deliver(c: Container, job: JobRow, fields: JsonDict) -> None:
    """Render, store and save the text. The PDF is made only now, so a stopped job leaves none."""
    user_id, session_id = job.user_id, str(job.session_id)
    session = c.sessions.get(user_id, session_id)
    if session is None or session.status != "succeeded":
        raise LookupError("session not found")
    live = dict(c.master_profiles.get_default(user_id) or {})
    profile = source_profile(session, live)
    name = profile.get("full_name", "")
    renderer = c.make_cover_letter_renderer()
    pdf = renderer.render_to_pdf(
        cl_data=fields["letter"],
        tone=fields["tone"],
        candidate_name=name,
        bangla=bool(profile.get("bangla_mode", False)),
    )
    text = renderer.to_plain_text(fields["letter"], name)
    try:
        store_pdf(c, user_id, session_id, "cover_letter", pdf, COVER_LETTER_RENDER)
    except DbConflict:  # the same bytes are recorded already
        _log.info("job.letter_render_exists", job_id=job.id)
    saved = c.sessions.update_if_status(user_id, session_id, "succeeded", cover_letter_text=text)
    if not saved:
        raise LookupError("session not saved")
