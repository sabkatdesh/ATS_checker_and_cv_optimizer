"""Turns the app's CV data (UniversalCVStructured as a dict) into the template view shape."""

from typing import Any

from app.rendering.extras import RenderExtras
from app.rendering.i18n import SKILL_GROUPS

View = dict[str, Any]


def _ym(value: Any) -> str | None:
    """'2021-03' from a date, an ISO string or None."""
    return str(value)[:7] if value else None


def _text(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def _rows(cv: dict[str, Any], key: str) -> list[dict[str, Any]]:
    return [r for r in (cv.get(key) or []) if isinstance(r, dict)]


def _link_label(url: str) -> str:
    return url.split("://", 1)[-1].rstrip("/")


def _contact(meta: dict[str, Any]) -> dict[str, Any]:
    links = []
    for value in [meta.get("linkedin"), *((meta.get("optional_links") or {}).values())]:
        if _text(value):
            links.append({"label": _link_label(str(value)), "url": str(value)})
    return {
        "email": _text(meta.get("email")),
        "phone": _text(meta.get("phone")),
        "location": _text(meta.get("location")),
        "links": links,
    }


def _experience(cv: dict[str, Any]) -> list[View]:
    out = []
    for e in _rows(cv, "work_experience"):
        bullets = [*(e.get("responsibilities") or []), *(e.get("achievements") or [])]
        tools = ", ".join(e.get("tools_used") or [])
        out.append(
            {
                "title": e.get("job_title") or "",
                "org": _text(e.get("company_name")),
                "location": None,
                "start": _ym(e.get("start_date")),
                "end": _ym(e.get("end_date")),
                "bullets": [b for b in bullets if _text(b)],
                "tools": tools or None,
            }
        )
    return out


def _volunteering(cv: dict[str, Any]) -> list[View]:
    out = []
    for v in _rows(cv, "volunteering"):
        role, org = _text(v.get("role")), _text(v.get("organization"))
        out.append(
            {
                "title": role or org or "",
                "org": org if role else None,
                "location": None,
                "start": _ym(v.get("start_date")),
                "end": _ym(v.get("end_date")),
                "bullets": [v["description"]] if _text(v.get("description")) else [],
            }
        )
    return out


def _education(cv: dict[str, Any]) -> list[View]:
    out = []
    for e in _rows(cv, "education"):
        degree = " ".join(p for p in (_text(e.get("degree")), _text(e.get("field_of_study"))) if p)
        if _text(e.get("degree")) and _text(e.get("field_of_study")):
            degree = f"{e['degree'].strip()}, {e['field_of_study'].strip()}"
        out.append(
            {
                "degree": degree,
                "institution": _text(e.get("institution")) or "",
                "year": e.get("graduation_year"),
                "detail": _text(e.get("grade")),
            }
        )
    return out


def _skills(cv: dict[str, Any], locale: str) -> list[View]:
    block = cv.get("skills") or {}
    names = SKILL_GROUPS[locale]
    return [
        {"name": names[k], "items": [s for s in block.get(k) or [] if _text(s)]}
        for k in ("hard_skills", "tools", "frameworks", "cloud_platforms", "soft_skills")
        if any(_text(s) for s in block.get(k) or [])
    ]


def _publication(p: dict[str, Any]) -> str:
    head = " ".join(
        x for x in (_text(p.get("authors")), f"({p['year']})." if p.get("year") else None) if x
    )
    tail = ". ".join(
        x
        for x in (
            _text(p.get("title")),
            _text(p.get("journal_or_venue")),
            _text(p.get("doi_or_url")),
        )
        if x
    )
    return f"{head} {tail}".strip() + ("" if tail.endswith(".") else ".")


def build_view(cv: dict[str, Any], locale: str, extras: RenderExtras | None = None) -> View:
    """The template view of `cv`. Empty sections stay empty lists so templates can hide them."""
    meta = cv.get("meta") or {}
    ex = extras or RenderExtras()
    jobs = _rows(cv, "work_experience")
    edu = _rows(cv, "education")
    headline = (
        ex.headline
        or (jobs[0].get("job_title") if jobs else None)
        or (edu[0].get("degree") if edu else None)
        or ""
    )
    return {
        "name": _text(meta.get("full_name")) or "",
        "name_bn": ex.name_bn,
        "headline": headline,
        "contact": _contact(meta),
        "personal": ex.personal_details.model_dump(exclude_none=True)
        if ex.personal_details
        else None,
        "summary": _text(cv.get("professional_summary")),
        "experience": _experience(cv),
        "projects": [
            {
                "title": p.get("title") or "",
                "desc": _text(p.get("description")) or "",
                "tech": p.get("technologies") or [],
                "url": _text(p.get("url")),
            }
            for p in _rows(cv, "projects")
        ],
        "education": _education(cv),
        "skills": _skills(cv, locale),
        "certifications": [
            {
                "name": c.get("name") or "",
                "issuer": _text(c.get("issuer")) or "",
                "year": c.get("year"),
            }
            for c in _rows(cv, "certifications")
        ],
        "licenses": [
            {
                "name": r.get("name") or "",
                "body": _text(r.get("issuing_body")) or "",
                "number": _text(r.get("license_number")) or "",
                "valid": _text(r.get("valid_until")) or "",
            }
            for r in _rows(cv, "licenses")
        ],
        "clinical_practice": [
            {
                "setting": c.get("setting") or "",
                "role": _text(c.get("role")),
                "institution": _text(c.get("institution")),
                "start": _ym(c.get("start_date")),
                "end": _ym(c.get("end_date")),
                "bullets": [b for b in c.get("responsibilities") or [] if _text(b)],
            }
            for c in _rows(cv, "clinical_practice")
        ],
        "trade_qualifications": [
            {
                "name": t.get("qualification") or "",
                "issuer": _text(t.get("certifying_body")) or "",
                "year": t.get("year"),
            }
            for t in _rows(cv, "trade_qualifications")
        ],
        "publications": [_publication(p) for p in _rows(cv, "publications")],
        "grants": [g.model_dump() for g in ex.grants],
        "teaching": [t.model_dump() for t in ex.teaching],
        "awards": [
            {
                "title": a.get("title") or "",
                "detail": " · ".join(
                    x for x in (_text(a.get("issuer")), _text(a.get("description"))) if x
                ),
                "year": a.get("year"),
            }
            for a in _rows(cv, "awards")
        ],
        "volunteering": _volunteering(cv),
        "languages": [
            {"name": lang.get("language") or "", "level": _text(lang.get("proficiency")) or ""}
            for lang in _rows(cv, "languages")
        ],
    }
