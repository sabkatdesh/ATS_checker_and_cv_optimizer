"""Section titles, labels and date formatting for English and Bangla CVs."""

import re
from typing import Literal

from markupsafe import Markup, escape

Locale = Literal["en", "bn"]

TITLES: dict[str, dict[str, str]] = {
    "en": {
        "summary": "Professional Summary",
        "experience": "Experience",
        "education": "Education",
        "skills": "Skills",
        "certifications": "Certifications",
        "projects": "Projects",
        "languages": "Languages",
        "awards": "Awards",
        "volunteering": "Volunteering",
        "publications": "Publications",
        "grants": "Grants and Funding",
        "teaching": "Teaching",
        "licenses": "Licences and Registration",
        "clinical_practice": "Clinical Practice",
        "trade_qualifications": "Trade Qualifications",
        "personal": "Personal Details",
    },
    "bn": {
        "summary": "সারসংক্ষেপ",
        "experience": "কর্ম অভিজ্ঞতা",
        "education": "শিক্ষাগত যোগ্যতা",
        "skills": "দক্ষতা",
        "certifications": "প্রশিক্ষণ ও সনদ",
        "projects": "প্রকল্প",
        "languages": "ভাষা",
        "awards": "পুরস্কার ও স্বীকৃতি",
        "volunteering": "স্বেচ্ছাসেবা",
        "publications": "প্রকাশনা",
        "grants": "অনুদান",
        "teaching": "শিক্ষকতা",
        "licenses": "লাইসেন্স ও নিবন্ধন",
        "clinical_practice": "ক্লিনিক্যাল অভিজ্ঞতা",
        "trade_qualifications": "ট্রেড যোগ্যতা",
        "personal": "ব্যক্তিগত তথ্য",
    },
}
PERSONAL_LABELS: dict[str, dict[str, str]] = {
    "en": {
        "dob": "Date of birth",
        "nationality": "Nationality",
        "father": "Father's name",
        "mother": "Mother's name",
        "marital": "Marital status",
        "address": "Permanent address",
    },
    "bn": {
        "dob": "জন্ম তারিখ",
        "nationality": "জাতীয়তা",
        "father": "পিতার নাম",
        "mother": "মাতার নাম",
        "marital": "বৈবাহিক অবস্থা",
        "address": "স্থায়ী ঠিকানা",
    },
}
SKILL_GROUPS: dict[str, dict[str, str]] = {
    "en": {
        "hard_skills": "Core skills",
        "tools": "Tools",
        "frameworks": "Frameworks",
        "cloud_platforms": "Cloud platforms",
        "soft_skills": "Soft skills",
    },
    "bn": {
        "hard_skills": "মূল দক্ষতা",
        "tools": "টুলস",
        "frameworks": "ফ্রেমওয়ার্ক",
        "cloud_platforms": "ক্লাউড প্ল্যাটফর্ম",
        "soft_skills": "সফট স্কিল",
    },
}
_MONTHS = {
    "en": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(),
    "bn": "জানুয়ারি ফেব্রুয়ারি মার্চ এপ্রিল মে জুন জুলাই আগস্ট সেপ্টেম্বর অক্টোবর নভেম্বর ডিসেম্বর".split(),
}
PRESENT = {"en": "Present", "bn": "বর্তমান"}
_BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")
_BN_CHARS = r"[\u0980-\u09FF\u0964\u0965\u200c\u200d]+"
_BN_RUN = re.compile(_BN_CHARS + r"(?:[ \u00a0]+" + _BN_CHARS + r")*")


def digits(value: object, locale: str) -> str:
    """Bengali digits in a Bangla CV, unchanged otherwise."""
    text = "" if value is None else str(value)
    return text.translate(_BN_DIGITS) if locale == "bn" else text


def bengali_spans(value: object) -> Markup:
    """Escape text and wrap Bengali runs in <span class="bn"> so they get Bengali line spacing."""
    if value is None:
        return Markup("")
    escaped = str(escape(value))
    # `escaped` is already HTML-escaped, so marking the result safe is correct.
    return Markup(_BN_RUN.sub(lambda m: f'<span class="bn">{m.group(0)}</span>', escaped))  # noqa: S704


def _month_year(value: str, locale: str) -> str:
    parts = value.split("-")
    year = digits(parts[0], locale)
    if len(parts) > 1 and parts[1].isdigit() and 1 <= int(parts[1]) <= 12:
        return f"{_MONTHS[locale][int(parts[1]) - 1]} {year}"
    return year


def format_range(start: str | None, end: str | None, locale: str) -> str:
    """'Mar 2021 – Present'; a missing start shows only the end; nothing when both are missing."""
    if not start and not end:
        return ""
    if not start:
        return _month_year(str(end), locale)
    until = _month_year(str(end), locale) if end else PRESENT[locale]
    return f"{_month_year(start, locale)} – {until}"
