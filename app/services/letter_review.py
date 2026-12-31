"""What still needs a decision in a cover letter before its PDF can be downloaded."""

from app.container import Container
from app.domain.cv.profile_to_cv import profile_to_universal_cv
from app.domain.trust.claims import build_evidence
from app.domain.trust.letter import LetterClaim, check_letter
from app.ports.repositories import SessionRow
from app.services.evidence import load_evidence, source_profile

MAX_CONFIRMED = 200


class LetterUnchecked(Exception):
    pass


def open_letter_claims(c: Container, user_id: str, session: SessionRow) -> list[LetterClaim]:
    if not session.cover_letter_text:
        return []
    live = {} if session.source_cv else dict(c.master_profiles.get_default(user_id) or {})
    cv = profile_to_universal_cv(source_profile(session, live)).cv
    evidence = load_evidence(session)
    support = build_evidence(cv, evidence.answers if evidence else None)
    skills = list(evidence.jd.skills.hard_skills) if evidence else []
    company = evidence.jd.company_name if evidence else None
    confirmed = set(session.letter_confirmed or [])
    found = check_letter(session.cover_letter_text, support, skills, company)
    return [claim for claim in found if claim.id not in confirmed]


def require_checked(c: Container, user_id: str, session: SessionRow) -> None:
    if open_letter_claims(c, user_id, session):
        raise LetterUnchecked


def confirm(c: Container, user_id: str, session: SessionRow, ids: list[str]) -> list[LetterClaim]:
    """Only claims the letter really has are stored. Returns what is still open."""
    open_now = open_letter_claims(c, user_id, session)
    accepted = [claim.id for claim in open_now if claim.id in set(ids)]
    if accepted:
        stored = [*(session.letter_confirmed or []), *accepted][-MAX_CONFIRMED:]
        c.sessions.update(user_id, session.id, letter_confirmed=stored)
    return [claim for claim in open_now if claim.id not in set(accepted)]
