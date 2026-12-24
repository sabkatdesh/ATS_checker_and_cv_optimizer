from datetime import date

from app.domain.cv.rewrite import RewrittenCV
from app.domain.cv.universal_cv import UniversalCVStructured
from app.domain.review.lines import build_lines
from app.domain.review.models import Line, LineDecision, ReviewState


def source() -> UniversalCVStructured:
    return UniversalCVStructured.model_validate(
        {
            "meta": {"full_name": "Test Person", "email": "t@example.com"},
            "professional_summary": "Backend engineer.",
            "skills": {"hard_skills": ["Python", "SQL"]},
            "work_experience": [
                {
                    "job_title": "Engineer",
                    "company_name": "Acme Ltd",
                    "start_date": date(2020, 1, 1),
                    "responsibilities": ["Built the billing API", "Wrote unit tests"],
                },
                {
                    "job_title": "Intern",
                    "company_name": "Old Shop",
                    "responsibilities": ["Answered phones"],
                },
            ],
            "education": [{"degree": "BSc", "institution": "Dhaka University"}],
        }
    )


def rewritten(**changes) -> RewrittenCV:
    data = source().model_dump(mode="json") | changes
    return RewrittenCV.model_validate(data)


def job(bullets: list[str], **fields) -> dict:
    base = source().work_experience[0].model_dump(mode="json")
    return base | {"responsibilities": bullets} | fields


def line(cv: RewrittenCV, text: str, lines: list[Line] | None = None) -> Line:
    found = [x for x in lines or build_lines(source(), cv) if text in (x.after, x.before)]
    assert len(found) == 1, (text, found)
    return found[0]


def review(**by_line: str | tuple[str, str]) -> ReviewState:
    decisions = {
        line_id: LineDecision(decision=value)
        if isinstance(value, str)
        else LineDecision(decision=value[0], text=value[1])
        for line_id, value in by_line.items()
    }
    return ReviewState(lines=decisions)
