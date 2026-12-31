"""cv_sessions access for app_backend. Every query is scoped by user_id; ids are UUIDv7 text.

PDF paths come from renders: the CV via current_render_id, the cover letter via its renders
row marked template_id = 'cover_letter'. Both joins also require the same user_id.
"""

from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from app.adapters.db.errors import map_db_errors
from app.ports.repositories import (
    SESSION_JSON_COLUMNS,
    SESSION_UPDATABLE,
    JsonDict,
    SessionRow,
    is_uuid,
)

_LIGHT = (
    "s.id::text as id, s.user_id::text as user_id, s.status, s.awaiting_kind, s.jd_text, "
    "s.jd_domain, s.template_id, s.options, s.score_before, s.score_after, s.score_breakdown, "
    "s.cover_letter_text, s.current_render_id::text as current_render_id, s.created_at, "
    "s.paid_tier, s.price_credits, s.jd_title, s.jd_company, s.accent, s.locale, "
    "s.review_rev, s.open_claims, s.undelivered_credits, s.letter_confirmed, "
    "r.pdf_path as pdf_path, "
    "coalesce(r.thumbnail_path, (select t.thumbnail_path from public.renders t "
    "where t.session_id = s.id and t.user_id = s.user_id and t.pdf_path is not null "
    "and t.thumbnail_path is not null order by t.created_at desc limit 1)) as thumbnail_path, "
    "(select c.pdf_path from public.renders c where c.session_id = s.id "
    "and c.user_id = s.user_id and c.template_id = 'cover_letter' "
    "order by c.created_at desc limit 1) as cover_letter_pdf_path"
)
_HEAVY = _LIGHT + (
    ", s.source_cv, s.tailored_cv, s.pipeline_summary, s.trust_report, s.ai_cv, s.evidence, "
    "s.accepted_changes"
)
_FROM = (
    "from public.cv_sessions s left join public.renders r "
    "on r.id = s.current_render_id and r.user_id = s.user_id and r.session_id = s.id"
)
_GET = f"select {_HEAVY} {_FROM} where s.user_id = %(user_id)s and s.id = %(session_id)s"
_LIST = (
    f"select {_LIGHT} {_FROM} where s.user_id = %(user_id)s "
    "order by s.created_at desc, s.id desc limit %(limit)s"
)
_LIST_BEFORE = (
    f"select {_LIGHT} {_FROM} where s.user_id = %(user_id)s "
    "and (s.created_at, s.id) < (%(before_at)s, %(before_id)s::uuid) "
    "order by s.created_at desc, s.id desc limit %(limit)s"
)
_IDS = "select s.id::text as id from public.cv_sessions s where s.user_id = %(user_id)s"
_CREATE = (
    "insert into public.cv_sessions "
    "(id, user_id, status, jd_text, source_cv, options, template_id, paid_tier, price_credits) "
    "values (%(session_id)s, %(user_id)s, %(status)s, %(jd_text)s, %(source_cv)s, "
    "%(options)s, %(template_id)s, %(paid_tier)s, %(price_credits)s)"
)

_TRANSITION = (
    "update public.cv_sessions set status = %(to_status)s, awaiting_kind = null "
    "where user_id = %(user_id)s and id = %(session_id)s and status = %(from_status)s"
)
_AND_KIND = " and awaiting_kind = %(from_kind)s"


def _row(r: JsonDict) -> SessionRow:
    created = r.get("created_at")
    return SessionRow(
        id=r["id"],
        user_id=r["user_id"],
        status=r["status"],
        awaiting_kind=r.get("awaiting_kind"),
        jd_text=r.get("jd_text"),
        jd_domain=r.get("jd_domain"),
        template_id=r.get("template_id"),
        options=dict(r.get("options") or {}),
        source_cv=r.get("source_cv"),
        score_before=r.get("score_before"),
        score_after=r.get("score_after"),
        score_breakdown=r.get("score_breakdown"),
        tailored_cv=r.get("tailored_cv"),
        trust_report=r.get("trust_report"),
        cover_letter_text=r.get("cover_letter_text"),
        current_render_id=r.get("current_render_id"),
        pipeline_summary=r.get("pipeline_summary"),
        created_at=created if isinstance(created, datetime) else None,
        pdf_path=r.get("pdf_path"),
        cover_letter_pdf_path=r.get("cover_letter_pdf_path"),
        paid_tier=r.get("paid_tier"),
        price_credits=r.get("price_credits"),
        jd_title=r.get("jd_title"),
        jd_company=r.get("jd_company"),
        accent=r.get("accent"),
        locale=r.get("locale"),
        ai_cv=r.get("ai_cv"),
        evidence=r.get("evidence"),
        accepted_changes=r.get("accepted_changes"),
        letter_confirmed=r.get("letter_confirmed"),
        review_rev=r.get("review_rev") or 0,
        open_claims=r.get("open_claims") or 0,
        thumbnail_path=r.get("thumbnail_path"),
        undelivered_credits=r.get("undelivered_credits") or 0,
    )


def insert_session(
    conn: Any,
    user_id: str,
    session_id: str,
    *,
    jd_text: str,
    source_cv: JsonDict,
    options: JsonDict,
    template_id: str,
    paid_tier: str | None = None,
    price_credits: int | None = None,
    status: str = "running",
) -> None:
    """Insert a session on the caller's connection (and so in its transaction)."""
    if not is_uuid(session_id):
        raise ValueError("session_id must be a canonical UUID")
    conn.execute(
        _CREATE,
        {
            "user_id": user_id,
            "session_id": session_id,
            "jd_text": jd_text,
            "source_cv": Jsonb(source_cv),
            "options": Jsonb(options),
            "template_id": template_id,
            "paid_tier": paid_tier,
            "price_credits": price_credits,
            "status": status,
        },
    )


def check_update_columns(fields: JsonDict) -> None:
    unknown = sorted(set(fields) - SESSION_UPDATABLE)
    if unknown:
        raise ValueError(f"cv_sessions columns not updatable: {', '.join(unknown)}")


class PgSessionRepo:
    def __init__(self, pool: Any) -> None:
        self._pool = pool

    def create(
        self,
        user_id: str,
        session_id: str,
        *,
        jd_text: str,
        source_cv: JsonDict,
        options: JsonDict,
        template_id: str,
    ) -> None:
        with map_db_errors(), self._pool.connection() as conn:
            insert_session(
                conn,
                user_id,
                session_id,
                jd_text=jd_text,
                source_cv=source_cv,
                options=options,
                template_id=template_id,
            )

    def get(self, user_id: str, session_id: str) -> SessionRow | None:
        if not is_uuid(session_id):
            return None
        with map_db_errors(), self._pool.connection() as conn:
            r = conn.execute(_GET, {"user_id": user_id, "session_id": session_id}).fetchone()
        return _row(r) if r else None

    def list_for_user(
        self, user_id: str, limit: int = 50, before: tuple[datetime, str] | None = None
    ) -> list[SessionRow]:
        params: JsonDict = {"user_id": user_id, "limit": limit}
        if before is not None:
            params |= {"before_at": before[0], "before_id": before[1]}
        with map_db_errors(), self._pool.connection() as conn:
            rows = conn.execute(_LIST if before is None else _LIST_BEFORE, params).fetchall()
        return [_row(r) for r in rows]

    def session_ids(self, user_id: str) -> list[str]:
        with map_db_errors(), self._pool.connection() as conn:
            rows = conn.execute(_IDS, {"user_id": user_id}).fetchall()
        return [r["id"] for r in rows]

    def update(self, user_id: str, session_id: str, **fields: Any) -> None:
        self._write(user_id, session_id, None, fields)

    def update_if_status(
        self, user_id: str, session_id: str, expected_status: str, /, **fields: Any
    ) -> bool:
        return self._write(user_id, session_id, expected_status, fields)

    def update_if_rev(self, user_id: str, session_id: str, rev: int, /, **fields: Any) -> bool:
        return self._write(user_id, session_id, None, fields, rev=rev)

    def _write(
        self,
        user_id: str,
        session_id: str,
        expected_status: str | None,
        fields: JsonDict,
        *,
        rev: int | None = None,
    ) -> bool:
        check_update_columns(fields)
        if not fields or not is_uuid(session_id):
            return False
        # Column names come only from the allow-list above, never from input.
        assignments = ", ".join(f"{col} = %({col})s" for col in fields)
        sql = (
            f"update public.cv_sessions set {assignments} "  # noqa: S608
            "where user_id = %(user_id)s and id = %(session_id)s"
        )
        params: JsonDict = {
            col: Jsonb(v) if col in SESSION_JSON_COLUMNS and v is not None else v
            for col, v in fields.items()
        }
        params.update(user_id=user_id, session_id=session_id)
        if expected_status is not None:
            sql += " and status = %(expected_status)s"
            params["expected_status"] = expected_status
        if rev is not None:
            sql += " and review_rev = %(expected_rev)s"
            params["expected_rev"] = rev
        with map_db_errors(), self._pool.connection() as conn:
            cur = conn.execute(sql, params)
        return bool(cur.rowcount == 1)

    def transition(
        self,
        user_id: str,
        session_id: str,
        from_status: str,
        from_awaiting_kind: str | None,
        to_status: str,
    ) -> bool:
        if not is_uuid(session_id):
            return False
        params: JsonDict = {
            "user_id": user_id,
            "session_id": session_id,
            "from_status": from_status,
            "to_status": to_status,
        }
        sql = _TRANSITION
        if from_awaiting_kind is not None:
            sql += _AND_KIND
            params["from_kind"] = from_awaiting_kind
        with map_db_errors(), self._pool.connection() as conn:
            cur = conn.execute(sql, params)
        return bool(cur.rowcount == 1)
