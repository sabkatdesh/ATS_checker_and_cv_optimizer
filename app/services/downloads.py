"""A fresh, short-lived download link. The CV link exists only once every hard claim is decided."""

import re
from dataclasses import dataclass

from app.container import Container
from app.ports.blob_storage import RENDERS_BUCKET, signed_url_for_user
from app.ports.repositories import SessionRow
from app.services.letter_review import require_checked
from app.services.previews import finished_session, is_paid, render_request


class ClaimsUnresolved(Exception):
    def __init__(self, open_claims: int) -> None:
        super().__init__("claims unresolved")
        self.open = open_claims


class LetterMissing(Exception):
    pass


@dataclass(frozen=True)
class Download:
    url: str
    filename: str
    expires_in: int


def _filename(prefix: str, session: SessionRow) -> str:
    """ASCII only: the company, else the day the CV was made."""
    name = re.sub(r"[^A-Za-z0-9]+", "-", session.jd_company or "").strip("-")[:40]
    if not name:
        name = session.created_at.date().isoformat() if session.created_at else "download"
    return f"{prefix}-{name}.pdf"


def _link(c: Container, user_id: str, path: str, filename: str) -> Download:
    ttl = c.settings.storage.signed_url_ttl_s
    url = signed_url_for_user(c.storage, user_id, RENDERS_BUCKET, path, ttl, download_name=filename)
    return Download(url, filename, ttl)


def cv_download(c: Container, user_id: str, session_id: str) -> Download:
    """The same request as the preview of the current template, so it is the same file."""
    session = finished_session(c, user_id, session_id)
    if session.open_claims:
        raise ClaimsUnresolved(session.open_claims)
    template = c.templates.get_active(session.template_id or "classic")
    if template is None or not is_paid(session, template):
        template = c.templates.get_active("classic") or {"id": "classic", "tier": "standard"}
    request = render_request(c, user_id, session, template, None, None, watermark=False)
    record = c.render_service.get_or_render(user_id, session.id, request)
    if record.id != session.current_render_id and str(template["id"]) == session.template_id:
        c.sessions.update_if_rev(
            user_id, session.id, session.review_rev, current_render_id=record.id
        )
    return _link(c, user_id, str(record.pdf_path), _filename("CV", session))


def letter_download(c: Container, user_id: str, session_id: str) -> Download:
    session = finished_session(c, user_id, session_id)
    if not session.cover_letter_pdf_path:
        raise LetterMissing
    require_checked(c, user_id, session)
    name = _filename("Cover-letter", session)
    return _link(c, user_id, session.cover_letter_pdf_path, name)
