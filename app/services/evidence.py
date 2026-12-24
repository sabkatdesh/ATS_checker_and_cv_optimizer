"""What a run started from and what it learned, as kept on its session row."""

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from app.domain.ats.schemas import AtsMatch
from app.domain.jd.meta import jd_meta
from app.domain.jd.schemas import JobDescriptionStructured
from app.domain.questions.schemas import GapAnswers
from app.ports.repositories import JsonDict, SessionRow


class Evidence(BaseModel):
    """Enough to re-score and re-check an edited CV. Personal data: never logged."""

    jd: JobDescriptionStructured
    answers: GapAnswers | None = None
    ats: AtsMatch | None = None


def evidence_from(result: Mapping[str, Any]) -> Evidence | None:
    """From a finished run's state; None when the job post was never read."""
    if result.get("jd") is None:
        return None
    return Evidence(jd=result["jd"], answers=result.get("answers"), ats=result.get("ats"))


def load_evidence(row: SessionRow) -> Evidence | None:
    """None for a session finished before evidence was kept."""
    return None if row.evidence is None else Evidence.model_validate(row.evidence)


def jd_fields(values: Mapping[str, Any]) -> JsonDict:
    """The session's title and company columns; empty before the job post was read."""
    jd = values.get("jd")
    if jd is None:
        return {}
    meta = jd_meta(jd)
    return {"jd_title": meta.title, "jd_company": meta.company}


def source_profile(row: SessionRow, live: JsonDict) -> JsonDict:
    """The profile as it was at Start; the live one for a session that kept no snapshot."""
    return dict(row.source_cv or live)
