"""Which claims still lack support, given what the person decided."""

import hashlib

from app.domain.cv.rewrite import TEXT_LIMIT, RewrittenCV
from app.domain.review.models import ClaimState, ClaimView, Line, ReviewState
from app.domain.text.strings import iter_strings
from app.domain.trust.claims import SourceEvidence
from app.domain.trust.matching import find_unsupported
from app.domain.trust.normalise import normalise_text
from app.domain.trust.report import TrustReport, UnsupportedClaim


def claim_id(claim: UnsupportedClaim) -> str:
    key = f"{claim.kind}|{claim.section}|{normalise_text(claim.text)}"
    return hashlib.sha1(key.encode(), usedforsecurity=False).hexdigest()[:12]


def _quote(claim: UnsupportedClaim) -> str:
    """The words the claim is about ("40 in: Cut costs by 40%" -> the bullet)."""
    return normalise_text(claim.text.split(" in: ", 1)[-1])


def _shown(line: Line, review: ReviewState) -> str:
    choice = review.lines.get(line.id)
    if choice is not None and choice.decision == "edited" and line.editable:
        return choice.text or ""
    return line.after or ""


def _find_line(claim: UnsupportedClaim, lines: list[Line], review: ReviewState) -> Line | None:
    here = [x for x in lines if x.section == claim.section]
    if claim.kind == "date":  # "Acme: start 2020-01"
        label, _, rest = claim.text.rpartition(": ")
        which, _, value = rest.partition(" ")
        field, wanted = f"{which}_date", normalise_text(label)
        month = "" if value in ("none", "present") else value
        # Only a changed line that holds the claimed date: removing an unchanged one would
        # blank a correct date on another role at the same employer.
        return next(
            (
                x
                for x in here
                if x.field == field
                and x.state != "unchanged"
                and wanted in normalise_text(x.label)
                and (x.after or "").startswith(month)
            ),
            None,
        )
    quote = _quote(claim)
    if not quote:
        return None
    padded = f" {quote} "
    cut = len(claim.text) >= TEXT_LIMIT  # a truncated quote may end inside a word
    for text_of in (lambda x: _shown(x, review), lambda x: x.after or ""):
        for line in here:
            text = f" {normalise_text(text_of(line))} "
            if padded in text or (cut and f" {quote}" in text):
                return line
    # "PhD Physics" is two fields: take the changed line whose words the claim contains
    return next(
        (
            x
            for x in here
            if x.state in ("changed", "added")
            and (words := normalise_text((x.after or "").split(" at ")[0]))
            and f" {words} " in padded
        ),
        None,
    )


def view_claims(
    report: TrustReport,
    evidence: SourceEvidence,
    cv: RewrittenCV,
    lines: list[Line],
    review: ReviewState,
) -> list[ClaimView]:
    """The report's claims, plus any the current CV adds through the person's own edits."""
    now, _ = find_unsupported(evidence, cv)
    current = {claim_id(c): c for c in now}
    all_text = normalise_text("\n".join(t for _, t in iter_strings(cv, skip=("change_log",))))
    reported = {claim_id(c): c for c in report.unsupported_claims}

    def view(ident: str, claim: UnsupportedClaim) -> ClaimView:
        line = _find_line(claim, lines, review)
        choice = review.lines.get(line.id) if line else None
        edited = choice is not None and choice.decision == "edited"
        judged = claim.layer == "judge"
        present = _quote(claim) in all_text if judged else ident in current
        state: ClaimState
        said = review.claims.get(ident)
        if said == "kept":
            state = "kept"
        elif not present:  # "removed" holds only while the words are gone: undo reopens it
            state = "removed" if said == "removed" else "resolved"
        else:
            state = "from_you" if edited else "open"
        return ClaimView(
            id=ident,
            kind=claim.kind,
            reason=claim.reason,
            text=claim.text,
            section=claim.section,
            severity=claim.severity,
            line_id=line.id if line else None,
            state=state,
        )

    return [view(i, c) for i, c in {**current, **reported}.items()]


def open_hard(claims: list[ClaimView]) -> int:
    return sum(c.state == "open" and c.severity == "hard" for c in claims)
