"""What a finished run keeps so its CV can be re-scored and re-checked."""

import json

from app.domain.ats.schemas import non_ats_match
from app.domain.questions.schemas import GapAnswers
from app.ports.repositories import SessionRow
from app.services.evidence import evidence_from, jd_fields, load_evidence, source_profile
from tests.pipeline.helpers import tech_jd

BANGLA = "আমি পাঁচ বছর Kubernetes চালিয়েছি"


def _row(**cols) -> SessionRow:
    return SessionRow(id="s", user_id="u", status="succeeded", **cols)


def test_evidence_round_trips_bangla() -> None:
    jd = tech_jd().model_copy(update={"job_title": "সিনিয়র ইঞ্জিনিয়ার"})
    answers = GapAnswers(answers={"q1": BANGLA})
    evidence = evidence_from({"jd": jd, "answers": answers, "ats": non_ats_match()})
    assert evidence is not None
    stored = json.loads(json.dumps(evidence.model_dump(mode="json"), ensure_ascii=False))
    loaded = load_evidence(_row(evidence=stored))
    assert loaded == evidence
    assert loaded.answers is not None and loaded.answers.answers["q1"] == BANGLA


def test_old_session_without_evidence_loads_as_none() -> None:
    assert load_evidence(_row()) is None


def test_no_job_post_means_no_evidence_and_no_title() -> None:
    assert evidence_from({}) is None
    assert jd_fields({}) == {}


def test_source_profile_prefers_the_snapshot() -> None:
    live = {"full_name": "Now"}
    assert source_profile(_row(source_cv={"full_name": "Then"}), live) == {"full_name": "Then"}
    assert source_profile(_row(source_cv={}), live) == live
    assert source_profile(_row(), live) == live
