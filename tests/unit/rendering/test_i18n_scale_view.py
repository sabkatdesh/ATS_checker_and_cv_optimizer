"""Dates, Bengali spans, compact scaling and the CV view adapter."""

import pytest

from app.rendering.css_scale import scale_css
from app.rendering.extras import PersonalDetails, RenderExtras
from app.rendering.i18n import bengali_spans, digits, format_range
from app.rendering.view_model import build_view


def test_range_with_open_end_says_present() -> None:
    assert format_range("2021-03", None, "en") == "Mar 2021 – Present"


def test_range_with_missing_start_shows_only_the_end() -> None:
    assert format_range(None, "2020-05", "en") == "May 2020"
    assert format_range(None, None, "en") == ""


def test_year_only_values_stay_years() -> None:
    assert format_range("2019", "2021", "en") == "2019 – 2021"


def test_bangla_range_uses_bengali_digits_and_months() -> None:
    assert format_range("2021-03", None, "bn") == "মার্চ ২০২১ – বর্তমান"


def test_digits_only_change_in_bangla() -> None:
    assert digits("2024", "en") == "2024" and digits("2024", "bn") == "২০২৪"
    assert digits(None, "bn") == ""


def test_bengali_runs_are_wrapped_and_text_is_escaped() -> None:
    out = str(bengali_spans("Dhaka ঢাকা <b>"))
    assert '<span class="bn">ঢাকা</span>' in out and "&lt;b&gt;" in out


def test_scale_changes_fonts_and_spacing_but_not_page_rules() -> None:
    css = "@page { margin: 16mm 18mm; }\nbody { font-size: 10pt; margin-top: 4mm; }\n.x { margin-left: -5mm; }"
    out = scale_css(css, 0.9, 0.8)
    assert "margin: 16mm 18mm" in out
    assert "font-size: 9pt" in out and "margin-top: 3.2mm" in out
    assert "margin-left: -5mm" in out


def test_scale_identity() -> None:
    css = ".a { font-size: 10pt; padding: 2mm 4mm; }"
    assert scale_css(css, 1.0, 1.0).replace(" ", "") == css.replace(" ", "")


CV = {
    "meta": {
        "full_name": "Nadia Rahman",
        "email": "n@x.com",
        "phone": "+880",
        "location": "Dhaka",
        "linkedin": "https://linkedin.com/in/n",
        "optional_links": {"github": "https://github.com/n"},
    },
    "professional_summary": " Builds things. ",
    "skills": {
        "hard_skills": ["Python"],
        "soft_skills": [],
        "tools": ["Git"],
        "frameworks": [],
        "cloud_platforms": [],
    },
    "work_experience": [
        {
            "job_title": "Engineer",
            "company_name": "Acme",
            "start_date": "2021-03-01",
            "end_date": None,
            "responsibilities": ["Built X"],
            "achievements": ["Cut Y"],
            "tools_used": ["Python", "AWS"],
        }
    ],
    "education": [
        {"degree": "BSc", "field_of_study": "CSE", "institution": "BUET", "graduation_year": 2019}
    ],
    "volunteering": [{"role": "Mentor", "organization": "Code Club", "description": "Taught kids"}],
}


def test_view_maps_the_production_shape() -> None:
    v = build_view(CV, "en")
    assert v["name"] == "Nadia Rahman" and v["summary"] == "Builds things."
    job = v["experience"][0]
    assert job["org"] == "Acme" and job["start"] == "2021-03" and job["end"] is None
    assert job["bullets"] == ["Built X", "Cut Y"] and job["tools"] == "Python, AWS"
    assert v["education"][0]["degree"] == "BSc, CSE"
    assert [g["name"] for g in v["skills"]] == ["Core skills", "Tools"]
    assert v["headline"] == "Engineer"
    assert [link["label"] for link in v["contact"]["links"]] == [
        "linkedin.com/in/n",
        "github.com/n",
    ]
    assert v["volunteering"][0]["title"] == "Mentor" and v["publications"] == []


def test_view_tolerates_missing_sections() -> None:
    v = build_view({"meta": {"full_name": "A"}}, "bn")
    assert v["experience"] == [] and v["skills"] == [] and v["headline"] == ""


def test_extras_flow_into_the_view_and_forbid_unknown_fields() -> None:
    ex = RenderExtras(personal_details=PersonalDetails(dob="1 Jan 1995", nationality="Bangladeshi"))
    assert build_view(CV, "en", ex)["personal"] == {
        "dob": "1 Jan 1995",
        "nationality": "Bangladeshi",
    }
    with pytest.raises(ValueError):
        PersonalDetails(religion="x")  # type: ignore[call-arg]
