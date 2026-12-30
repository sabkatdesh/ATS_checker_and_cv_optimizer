"""Numbers and job-post skills a cover letter states that nothing from the person supports."""

import re
from dataclasses import dataclass
from hashlib import sha256
from typing import Literal

from app.domain.trust.aliases import canonical_skill, skill_forms
from app.domain.trust.claims import SourceEvidence
from app.domain.trust.normalise import normalise_text, number_key, parse_numbers_with_tenure

# A sentence ends at a line break, or at . ! ? or the Bangla danda followed by a space.
_SENTENCE = re.compile(r"(?<=[.!?।])\s+|\n+")


@dataclass(frozen=True)
class LetterClaim:
    id: str
    sentence: str
    kind: Literal["number", "skill"]
    value: str


def _claim(sentence: str, kind: Literal["number", "skill"], value: str) -> LetterClaim:
    digest = sha256(f"{kind}\n{value}\n{normalise_text(sentence)}".encode()).hexdigest()[:16]
    return LetterClaim(digest, sentence, kind, value)


def _has(text_norm: str, phrase: str) -> bool:
    return f" {phrase} " in f" {text_norm} "


def _skill_known(forms: set[str], canonical: str, ev: SourceEvidence) -> bool:
    if any(c.kind == "skill" and c.norm == canonical for c in ev.cv_claims):
        return True
    return any(_has(ev.cv_text_norm, f) or _has(ev.answer_text_norm, f) for f in forms)


def _unknown_numbers(sentence: str, ev: SourceEvidence) -> list[str]:
    known = ev.cv_numbers | ev.answer_numbers
    return [
        number_key(value)
        for value, tenure in parse_numbers_with_tenure(sentence)
        if value not in known
        and not (tenure and value == value.to_integral_value() and value <= ev.max_years)
    ]


def check_letter(
    text: str, evidence: SourceEvidence, jd_skills: list[str], company: str | None
) -> list[LetterClaim]:
    skills = {canonical_skill(name): name for name in jd_skills if name.strip()}
    claims: dict[str, LetterClaim] = {}
    for raw in _SENTENCE.split(text):
        sentence = raw.strip()
        if not sentence:
            continue
        # The employer's own name is copied from the job post, not a claim about the person.
        own = re.sub(re.escape(company), " ", sentence, flags=re.I) if company else sentence
        found = [_claim(sentence, "number", value) for value in _unknown_numbers(own, evidence)]
        own_norm = normalise_text(own)
        for canonical, name in skills.items():
            forms = skill_forms(canonical)
            if any(_has(own_norm, f) for f in forms) and not _skill_known(
                forms, canonical, evidence
            ):
                found.append(_claim(sentence, "skill", name))
        claims.update({c.id: c for c in found})
    return list(claims.values())
