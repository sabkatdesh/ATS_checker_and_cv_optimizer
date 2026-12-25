"""Every template renders real CV data through the job the render pool runs."""

from typing import Any

import pytest

from app.rendering.extras import PersonalDetails, RenderExtras
from app.rendering.overflow import RenderTooLong
from app.rendering.registry import load_registry
from app.rendering.render_job import RenderJobInput, run_render_job
from app.rendering.view_model import build_view
from tests.unit.rendering._render_helpers import text_of

CV: dict[str, Any] = {
    "meta": {
        "full_name": "Test User",
        "email": "t@example.com",
        "phone": "+880",
        "location": "Dhaka",
    },
    "professional_summary": "Engineer who ships.",
    "skills": {"hard_skills": ["Python"], "tools": ["Git"]},
    "work_experience": [
        {
            "job_title": "Developer",
            "company_name": "Acme",
            "start_date": "2020-01-01",
            "end_date": None,
            "responsibilities": ["Built the billing service"],
            "achievements": [],
        }
    ],
    "education": [
        {"degree": "BSc", "field_of_study": "CSE", "institution": "BUET", "graduation_year": 2019}
    ],
}


def _pdf(cv: dict[str, Any], template_id: str = "classic", extras: Any = None) -> bytes:
    accent = load_registry().get(template_id).accent.default
    job = RenderJobInput(
        template_id, build_view(cv, "en", extras), "en", accent, None, watermark=False
    )
    out = run_render_job(job)
    assert out.pdf is not None
    return out.pdf


@pytest.mark.parametrize("template_id", [m.id for m in load_registry().active()])
def test_every_template_renders_real_cv_data(template_id: str) -> None:
    pdf = _pdf(CV, template_id)
    assert pdf.startswith(b"%PDF")
    text = text_of(pdf)
    assert "Test User" in text and "Built the billing service" in text and "BUET" in text


def test_extras_appear_on_templates_that_show_them() -> None:
    extras = RenderExtras(personal_details=PersonalDetails(nationality="Bangladeshi"))
    assert "Bangladeshi" in text_of(_pdf(CV, "bd-corporate-photo", extras))


def test_empty_cv_does_not_crash() -> None:
    assert _pdf({}).startswith(b"%PDF")


def test_far_too_long_a_cv_is_refused() -> None:
    with pytest.raises(RenderTooLong):
        _pdf({**CV, "work_experience": CV["work_experience"] * 120})
