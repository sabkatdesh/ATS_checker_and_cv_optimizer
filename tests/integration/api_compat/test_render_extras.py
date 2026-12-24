"""Render extras (BD personal details, grants, teaching): saved with the profile, printed on the
CV, and never part of what a model sees."""

import pathlib
import re

from app.domain.cv.profile_to_cv import profile_to_universal_cv
from app.rendering.extras import extras_from_profile
from tests.fakes.fake_auth import TOKEN_A

AUTH = {"Authorization": f"Bearer {TOKEN_A}"}
SECRET_FATHER = "Zahir Uddin Marker"
EXTRAS = {
    "personal_details": {"dob": "1 Jan 1995", "father": SECRET_FATHER, "marital": "Single"},
    "grants": [{"title": "Aquifer survey", "funder": "UGC", "amount": "BDT 2M", "year": "2022"}],
}


def test_profile_saves_and_returns_the_extras(client) -> None:
    r = client.post("/profile", headers=AUTH, json={"full_name": "Ana", "render_extras": EXTRAS})
    assert r.status_code == 200
    saved = client.get("/profile", headers=AUTH).json()["profile"]
    assert saved["render_extras"]["personal_details"]["father"] == SECRET_FATHER
    assert saved["full_name"] == "Ana"


def test_a_religion_or_id_field_is_refused(client) -> None:
    for field in ("religion", "nid", "blood_group", "gender"):
        body = {"render_extras": {"personal_details": {field: "x"}}}
        assert client.post("/profile", headers=AUTH, json=body).status_code == 422, field


def test_overlong_values_are_refused(client) -> None:
    body = {"render_extras": {"personal_details": {"father": "x" * 500}}}
    assert client.post("/profile", headers=AUTH, json=body).status_code == 422


def test_extras_never_enter_the_cv_data_a_model_reads() -> None:
    profile = {"full_name": "Ana", "summary": "Builds.", "render_extras": EXTRAS}
    conversion = profile_to_universal_cv(profile)
    dumped = conversion.cv.model_dump_json()
    assert SECRET_FATHER not in dumped and "Aquifer" not in dumped
    assert conversion.unknown_keys == 0  # recognised, so no "unknown profile key" warning


def test_the_pipeline_and_prompts_never_mention_the_extras() -> None:
    root = pathlib.Path("app")
    pattern = re.compile(r"render_extras|personal_details|RenderExtras")
    hits = [
        str(p)
        for folder in ("pipeline", "prompts", "adapters/llm")
        for p in (root / folder).rglob("*")
        if p.is_file()
        and p.suffix in {".py", ".md", ".txt", ".yaml", ".j2"}
        and pattern.search(p.read_text(encoding="utf-8", errors="ignore"))
    ]
    assert hits == []


def test_extras_from_profile_is_tolerant() -> None:
    assert extras_from_profile(None) is None
    assert extras_from_profile({"render_extras": "junk"}) is None
    assert extras_from_profile({"render_extras": {"personal_details": {"religion": "x"}}}) is None
    got = extras_from_profile({"render_extras": EXTRAS})
    assert got is not None and got.personal_details is not None
    assert got.personal_details.father == SECRET_FATHER


def test_saving_the_extras_again_replaces_them_all(client) -> None:
    client.post("/profile", headers=AUTH, json={"render_extras": EXTRAS})
    client.post("/profile", headers=AUTH, json={"render_extras": {"headline": "Banker"}})
    saved = client.get("/profile", headers=AUTH).json()["profile"]["render_extras"]
    assert saved["headline"] == "Banker"
    assert not saved.get("personal_details") and saved["grants"] == []
