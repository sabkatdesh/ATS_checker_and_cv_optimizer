"""A finished CV with one rewritten bullet that has a number the profile never had."""

from typing import Any

from app.domain.ats.schemas import compute_ats
from app.domain.cv.profile_to_cv import profile_to_universal_cv
from app.domain.cv.rewrite import RewrittenCV
from app.domain.jd.schemas import JobDescriptionStructured
from app.domain.trust.claims import build_evidence
from app.domain.trust.matching import find_unsupported
from app.domain.trust.policy import status_for
from app.domain.trust.report import TrustReport
from app.services.evidence import Evidence
from tests.fakes.backend import auth_header, fund
from tests.fakes.fake_auth import USER_A
from tests.pipeline.helpers import persona_profile

FLAGGED = "Built REST services that cut costs by 73%"
ORIGINAL = "Built REST services"


def seed_finished(backend: Any, **cols: Any) -> str:
    fund(backend, USER_A, 50)
    profile = persona_profile()
    backend.master_profiles.upsert_default(USER_A, profile)
    source = profile_to_universal_cv(profile).cv
    ai = RewrittenCV.model_validate(source.model_dump())
    ai.work_experience[0].responsibilities[0] = FLAGGED
    jd = JobDescriptionStructured()
    flagged, counts = find_unsupported(build_evidence(source, None), ai)
    report = TrustReport(status=status_for(flagged), unsupported_claims=flagged, sources=counts)
    cv = ai.model_dump(mode="json")
    row = {
        "status": "succeeded",
        "source_cv": profile,
        "tailored_cv": cv,
        "ai_cv": cv,
        "evidence": Evidence(jd=jd, ats=compute_ats(jd, ai)).model_dump(mode="json"),
        "pipeline_summary": {"trust_report": report.model_dump(mode="json")},
        "open_claims": 1,
        "template_id": "classic",
        "paid_tier": "standard",
        "jd_company": "Acme & Co.",
        "jd_title": "Engineer",
        "jd_domain": "tech",
        "accent": "#112233",
        "locale": "en",
    } | cols
    return backend.sessions.seed(USER_A, **row)


def result(client: Any, sid: str) -> dict[str, Any]:
    reply = client.get(f"/sessions/{sid}/result", headers=auth_header())
    assert reply.status_code == 200, reply.text
    return reply.json()


def patch(client: Any, sid: str, rev: int, **changes: Any) -> Any:
    return client.patch(
        f"/sessions/{sid}/review", json={"rev": rev, **changes}, headers=auth_header()
    )


def line_of(body: dict[str, Any], text: str) -> dict[str, Any]:
    lines = [x for s in body["sections"] for e in s["entries"] for x in e["lines"]]
    return next(x for x in lines if text in (x["after"], x["before"]))
