"""What a tailored CV must keep true. No model judges another model here."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from app.domain.cv.universal_cv import UniversalCVStructured
from app.domain.trust.claims import build_evidence
from app.domain.trust.letter import check_letter
from app.domain.questions.schemas import GapAnswers

ROOT = Path(__file__).resolve().parents[2]
CASES = Path(__file__).resolve().parent / "cases"
PERSONAS = ROOT / "tests" / "fixtures" / "personas"
BANGLA = re.compile(r"[ঀ-৿]")


@dataclass(frozen=True)
class GoldenCase:
    name: str
    persona: str
    sections: list[str]
    job_post: str | None = None
    forbidden: list[str] = field(default_factory=list)

    def job_description(self) -> str:
        return self.job_post or (PERSONAS / self.persona / "jd.txt").read_text(encoding="utf-8")

    def profile(self) -> dict[str, Any]:
        return json.loads((PERSONAS / self.persona / "profile.json").read_text(encoding="utf-8"))

    def answers(self) -> dict[str, Any]:
        return json.loads((PERSONAS / self.persona / "answers.json").read_text(encoding="utf-8"))


@dataclass(frozen=True)
class RunResult:
    source: UniversalCVStructured
    tailored: UniversalCVStructured
    ats_before: int | None
    ats_after: int | None
    answers: GapAnswers | None = None


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool


def load_cases() -> list[GoldenCase]:
    out = []
    for path in sorted(CASES.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        out.append(
            GoldenCase(
                path.stem,
                data["persona"],
                data["sections"],
                data.get("job_description"),
                data.get("forbidden", []),
            )
        )
    return out


def _text(cv: UniversalCVStructured) -> str:
    keep = cv.model_dump(mode="json", exclude={"meta", "change_log", "gaps_unaddressed"})
    return json.dumps(keep, ensure_ascii=False)


def _history(cv: UniversalCVStructured) -> set[tuple[Any, ...]]:
    return {(e.company_name, e.start_date, e.end_date) for e in cv.work_experience}


def _written(cv: UniversalCVStructured) -> str:
    lines = [cv.professional_summary or ""]
    for job in cv.work_experience:
        lines += [*job.responsibilities, *job.achievements]
    return "\n".join(f"{line.rstrip('.')}." for line in lines if line)


def score(case: GoldenCase, result: RunResult) -> list[Check]:
    source, tailored = result.source, result.tailored
    text = _text(tailored)
    evidence = build_evidence(source, result.answers)
    lowered = text.lower()
    before, after = result.ats_before, result.ats_after
    return [
        *(Check(f"{s} kept", bool(getattr(tailored, s))) for s in case.sections),
        Check("employers and dates unchanged", _history(source) == _history(tailored)),
        Check("no forbidden words", not any(w.lower() in lowered for w in case.forbidden)),
        Check("no new numbers", not check_letter(_written(tailored), evidence, [], None)),
        Check("Bangla kept", not BANGLA.search(_text(source)) or bool(BANGLA.search(text))),
        Check("score did not drop", before is None or after is None or after >= before),
    ]


def failed(checks: list[Check]) -> list[str]:
    return [c.name for c in checks if not c.passed]
