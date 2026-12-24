"""A finished run records how many hard claims the person still has to decide."""

from app.config.settings import AppSettings
from app.container import Container
from app.domain.cv.profile_to_cv import profile_to_universal_cv
from app.domain.cv.rewrite import RewrittenCV
from app.domain.jd.schemas import JobDescriptionStructured
from app.domain.trust.claims import build_evidence
from app.domain.trust.matching import find_unsupported
from app.domain.trust.report import TrustReport
from app.services.finalize import prepare_finish
from tests.fakes.backend import FakeBackend
from tests.fakes.fake_auth import USER_A
from tests.pipeline.helpers import persona_profile


def test_an_invented_number_is_counted():
    backend = FakeBackend()
    c = Container(
        AppSettings(_env_file=None, env="test"), **backend.repos(), pipeline=backend.pipeline
    )
    profile = persona_profile()
    source = profile_to_universal_cv(profile).cv
    cv = RewrittenCV.model_validate(source.model_dump())
    cv.work_experience[0].responsibilities[0] = "Built REST services that cut costs by 73%"
    flagged, _ = find_unsupported(build_evidence(source, None), cv)
    sid = backend.sessions.seed(USER_A, status="running", paid_tier="standard", price_credits=8)
    result = {
        "eligible": True,
        "tailored_cv": cv,
        "domain": "tech",
        "jd": JobDescriptionStructured(),
        "trust_report": TrustReport(status="fail", unsupported_claims=flagged),
    }
    finish = prepare_finish(c, sid, result, USER_A, profile)
    assert finish is not None and finish.fields["open_claims"] == 1
