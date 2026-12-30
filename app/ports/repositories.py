"""Repository ports for user-owned rows. Every method is scoped by user_id."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

JsonDict = dict[str, Any]


@dataclass(frozen=True)
class BonusState:
    verified_at: datetime | None
    granted_at: datetime | None
    review_at: datetime | None


class ProfileRepo(Protocol):
    def get_preferences(self, user_id: str) -> JsonDict: ...

    def save_preferences(self, user_id: str, prefs: JsonDict) -> None: ...

    def bonus_state(self, user_id: str) -> BonusState: ...

    def mark_bonus(self, user_id: str, *, granted: bool) -> None: ...

    def never_paid(self, user_id: str) -> bool:
        """True until the first purchase, and for a user with no profiles row."""
        ...


class MasterProfileRepo(Protocol):
    def get_default(self, user_id: str) -> JsonDict | None: ...

    def upsert_default(self, user_id: str, data: JsonDict) -> None: ...


class TemplateRepo(Protocol):
    def list_active(self) -> list[JsonDict]: ...

    def get_active(self, template_id: str) -> JsonDict | None:
        """None for an unknown or inactive template."""
        ...


# cv_sessions columns that update() may write; anything else is a programming error.
SESSION_UPDATABLE = frozenset(
    {
        "status",
        "awaiting_kind",
        "pipeline_summary",
        "jd_title",
        "jd_company",
        "jd_domain",
        "template_id",
        "score_before",
        "score_after",
        "score_breakdown",
        "tailored_cv",
        "trust_report",
        "cover_letter_text",
        "current_render_id",
        "paid_tier",
        "price_credits",
        "ai_cv",
        "evidence",
        "accepted_changes",
        "accent",
        "locale",
        "review_rev",
        "open_claims",
        "undelivered_credits",
        "letter_confirmed",
    }
)
SESSION_JSON_COLUMNS = frozenset(
    {
        "pipeline_summary",
        "score_breakdown",
        "tailored_cv",
        "trust_report",
        "options",
        "source_cv",
        "ai_cv",
        "evidence",
        "accepted_changes",
        "letter_confirmed",
    }
)
# renders rows for the cover-letter PDF carry this template_id marker.
COVER_LETTER_RENDER = "cover_letter"


@dataclass(frozen=True)
class SessionRow:
    """One cv_sessions row; pdf paths come from its renders rows (never a URL)."""

    id: str
    user_id: str
    status: str
    awaiting_kind: str | None = None
    jd_text: str | None = None
    jd_domain: str | None = None
    template_id: str | None = None
    options: JsonDict = field(default_factory=dict)
    source_cv: JsonDict | None = None
    score_before: int | None = None
    score_after: int | None = None
    score_breakdown: JsonDict | None = None
    tailored_cv: JsonDict | None = None
    trust_report: JsonDict | None = None
    cover_letter_text: str | None = None
    current_render_id: str | None = None
    pipeline_summary: JsonDict | None = None
    created_at: datetime | None = None
    pdf_path: str | None = None
    cover_letter_pdf_path: str | None = None
    paid_tier: str | None = None
    price_credits: int | None = None
    jd_title: str | None = None
    jd_company: str | None = None
    accent: str | None = None
    locale: str | None = None
    ai_cv: JsonDict | None = None
    evidence: JsonDict | None = None
    letter_confirmed: list[str] | None = None  # claim ids the person confirmed
    accepted_changes: JsonDict | None = None
    review_rev: int = 0
    open_claims: int = 0
    undelivered_credits: int = 0
    thumbnail_path: str | None = None


class SessionRepo(Protocol):
    def create(
        self,
        user_id: str,
        session_id: str,
        *,
        jd_text: str,
        source_cv: JsonDict,
        options: JsonDict,
        template_id: str,
    ) -> None: ...

    def get(self, user_id: str, session_id: str) -> SessionRow | None:
        """None for a missing row, another user's row and a malformed id."""
        ...

    def list_for_user(
        self, user_id: str, limit: int = 50, before: tuple[datetime, str] | None = None
    ) -> list[SessionRow]:
        """Newest first by (created_at, id); `before` continues after that row."""
        ...

    def session_ids(self, user_id: str) -> list[str]:
        """Every session id of the user (no limit); the checkpoint thread ids for a purge."""
        ...

    def update(self, user_id: str, session_id: str, **fields: Any) -> None:
        """Only SESSION_UPDATABLE columns; raises ValueError for anything else."""
        ...

    def update_if_status(
        self, user_id: str, session_id: str, expected_status: str, /, **fields: Any
    ) -> bool:
        """update() only while the row is still in expected_status; True when written."""
        ...

    def update_if_rev(self, user_id: str, session_id: str, rev: int, /, **fields: Any) -> bool:
        """update() only while the row's review_rev is still `rev`; True when written."""
        ...

    def transition(
        self,
        user_id: str,
        session_id: str,
        from_status: str,
        from_awaiting_kind: str | None,
        to_status: str,
    ) -> bool:
        """Compare-and-set: move the row to to_status (clearing awaiting_kind) only if it is
        still in from_status (and from_awaiting_kind, when given). True for the one winner."""
        ...


class RenderRepo(Protocol):
    def add(
        self, user_id: str, session_id: str, *, pdf_path: str, content_hash: str, template_id: str
    ) -> str:
        """Insert a renders row; an existing row with the same hash (same user) is reused."""
        ...

    def find(self, user_id: str, session_id: str, content_hash: str) -> JsonDict | None:
        """The cached render with this input hash for this user and session, or None."""
        ...

    def prunable(self, before: datetime, keep: int, limit: int) -> list[JsonDict]:
        """Cached CV renders older than `before`, past the `keep` newest of their session and
        not its current one; across all users. Never a letter."""
        ...

    def delete_render(self, render_id: str) -> bool:
        """Remove the row unless a session shows it now."""
        ...

    def add_render(self, user_id: str, session_id: str, row: JsonDict) -> str:
        """Insert a cached render (content_hash, template_id, template_version, pdf_path,
        pages, thumbnail_path, page_count, render_ms, warnings); an existing one is reused."""
        ...


class CreditReadRepo(Protocol):
    def balance(self, user_id: str) -> tuple[int, int]:
        """(balance, held); (0, 0) when the user has no balance row yet."""
        ...

    def ledger(self, user_id: str, limit: int = 50) -> list[JsonDict]: ...

    def grant(self, user_id: str, amount: int, kind: str, idem: str) -> int:
        """credits_grant(): idempotent by key; returns the new (or current) balance."""
        ...


class AuditRepo(Protocol):
    def write(self, *, actor: str | None, action: str, target: str | None, meta: JsonDict) -> None:
        """Insert-only. Never put an email, raw user id or token in target or meta."""
        ...


class BonusUnavailable(ValueError):
    """claim_signup_bonus() refused the claim (unknown user, bad bucket). No details."""

    def __init__(self) -> None:
        super().__init__("Signup bonus unavailable")


class GuardRepo(Protocol):
    def claim(
        self,
        user_id: str,
        ip_bucket: str,
        device_bucket: str | None,
        *,
        ip_max: int,
        device_max: int,
        amount: int,
        daily_max: int,
    ) -> str:
        """claim_signup_bonus(): guards + credits_grant in one transaction.

        Returns granted | already_granted | pending_review | email_not_verified. The ip bucket
        is counted per day, the device bucket for life. A SQL rejection raises
        BonusUnavailable."""
        ...


def is_uuid(value: object) -> bool:
    """Canonical hyphenated form only (what uuid7() and Postgres ::text produce)."""
    if not isinstance(value, str):
        return False
    try:
        return str(uuid.UUID(value)) == value.lower()
    except ValueError:
        return False
