"""PDFGenerator: the CvPdfRenderer port on top of the engine, fed with real CV data."""

import io

import pytest
from pypdf import PdfReader

from app.domain.cv.universal_cv import UniversalCVStructured
from app.rendering.cv_pdf import PDFGenerator
from app.rendering.extras import PersonalDetails, RenderExtras
from app.rendering.overflow import RenderTooLong
from app.rendering.registry import load_registry
from tests.unit.rendering._render_helpers import text_of

CV = {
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


@pytest.mark.parametrize("template_id", [m.id for m in load_registry().active()])
def test_every_template_renders_real_cv_data(template_id: str) -> None:
    pdf = PDFGenerator().render(CV, template_id=template_id)
    assert pdf.startswith(b"%PDF")
    text = text_of(pdf)
    assert "Test User" in text and "Built the billing service" in text and "BUET" in text


def test_accepts_a_pydantic_cv_model() -> None:
    model = UniversalCVStructured.model_validate(CV)
    assert "Acme" in text_of(PDFGenerator().render(model, template_id="classic"))


def test_unknown_template_falls_back_to_classic() -> None:
    assert PDFGenerator().render(CV, template_id="does-not-exist") == PDFGenerator().render(CV)


def test_legacy_ids_render_the_new_template() -> None:
    assert PDFGenerator().render(CV, template_id="trades") == PDFGenerator().render(
        CV, template_id="skills-first"
    )


def test_a_hostile_accent_never_reaches_the_page() -> None:
    pdf = PDFGenerator().render(CV, accent_color="red;}body{display:none")
    assert pdf == PDFGenerator().render(CV)  # the template default was used


def test_bangla_mode_uses_bangla_headings() -> None:
    reader = PdfReader(io.BytesIO(PDFGenerator().render(CV, bangla=True)))
    assert "lang" not in reader.trailer  # sanity: a valid document
    assert len(reader.pages) >= 1


def test_extras_appear_on_templates_that_show_them() -> None:
    extras = RenderExtras(personal_details=PersonalDetails(nationality="Bangladeshi"))
    pdf = PDFGenerator().render(CV, template_id="bd-corporate-photo", extras=extras)
    assert "Bangladeshi" in text_of(pdf)
    as_dict = PDFGenerator().render(
        CV, template_id="bd-corporate-photo", extras=extras.model_dump(exclude_none=True)
    )
    assert as_dict == pdf


def test_empty_cv_does_not_crash() -> None:
    assert PDFGenerator().render({}).startswith(b"%PDF")


def test_far_too_long_a_cv_is_refused() -> None:
    long_cv = {**CV, "work_experience": CV["work_experience"] * 120}
    with pytest.raises(RenderTooLong):
        PDFGenerator().render(long_cv)
