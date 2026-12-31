from datetime import date

from app.domain.cv.profile_to_cv import profile_to_universal_cv
from app.domain.trust.claims import build_evidence
from app.domain.trust.letter import check_letter

PROFILE = {
    "full_name": "Synthetic Person",
    "work_experience": [
        {
            "job_title": "Officer",
            "company_name": "Sample Bank",
            "start_date": "2021-01-01",
            "end_date": "2025-01-01",
            "responsibilities": ["Prepared management information for 12 branches."],
        }
    ],
}
JD_SKILLS = ["SQL", "Management Information"]


def check(text: str, company: str | None = None) -> list[tuple[str, str]]:
    evidence = build_evidence(profile_to_universal_cv(PROFILE).cv, None, date(2026, 12, 31))
    return [(c.kind, c.value) for c in check_letter(text, evidence, JD_SKILLS, company)]


def test_a_skill_the_cv_never_names_is_flagged() -> None:
    assert check("I built management information in SQL.") == [("skill", "SQL")]


def test_numbers_the_source_holds_are_fine_and_others_are_not() -> None:
    assert check("I support 12 branches with 4 years of experience.") == []
    assert check("I cut costs by 40%.") == [("number", "40")]


def test_the_company_name_and_dates_are_never_flagged() -> None:
    assert check("I want to join 10 Minute School in 2027.", "10 Minute School") == []


def test_an_id_stays_until_the_sentence_changes() -> None:
    evidence = build_evidence(profile_to_universal_cv(PROFILE).cv, None, date(2026, 12, 31))
    first = check_letter("Hello. I use SQL daily.", evidence, JD_SKILLS, None)
    again = check_letter("I use SQL daily. Goodbye.", evidence, JD_SKILLS, None)
    changed = check_letter("I use SQL weekly.", evidence, JD_SKILLS, None)
    assert first[0].id == again[0].id != changed[0].id
    assert first[0].sentence == "I use SQL daily."
